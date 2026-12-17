"""Services audio sans dépendance à une requête HTTP.

Les traitements lourds sont toujours déclenchés par la commande
``process_transcriptions``. Ainsi un clic dans l'interface ne bloque pas un
worker web et peut être confié plus tard à Celery/Redis sans changer l'API.
"""
import io
import os
import wave
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import AudioSegment, AudioSpeaker, AudioTranscription, TranscriptionJob


MIME_BY_EXT = {
    ".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4",
    ".flac": "audio/flac", ".ogg": "audio/ogg",
}


def probe(data, name):
    """Vérifie la signature réelle et retourne ``(mime, durée)``.

    Mutagen est utilisé lorsqu'il est disponible : il refuse notamment les
    conteneurs corrompus et calcule la durée des formats compressés.
    """
    ext = os.path.splitext(name)[1].lower()
    if ext not in MIME_BY_EXT or len(data) < 12:
        raise ValueError("Unsupported or empty audio file.")
    sig_ok = {
        ".wav": data[:4] == b"RIFF" and data[8:12] == b"WAVE",
        ".mp3": data[:3] == b"ID3" or (data[0] == 0xff and data[1] & 0xe0 == 0xe0),
        ".m4a": data[4:8] == b"ftyp",
        ".flac": data[:4] == b"fLaC",
        ".ogg": data[:4] == b"OggS",
    }[ext]
    if not sig_ok:
        raise ValueError("The file content does not match its audio extension.")
    duration = 0.0
    if ext == ".wav":
        try:
            with wave.open(io.BytesIO(data), "rb") as source:
                duration = source.getnframes() / float(source.getframerate())
        except (wave.Error, EOFError, ZeroDivisionError) as exc:
            raise ValueError("Corrupted WAV file.") from exc
    try:
        from mutagen import File as mutagen_file
        parsed = mutagen_file(io.BytesIO(data))
        if parsed is None or not getattr(parsed, "info", None):
            raise ValueError("Corrupted or unsupported audio container.")
        duration = float(parsed.info.length)
    except ImportError:
        # WAV remains safely checked with the standard library. Other formats
        # need Mutagen in production for robust duration/corruption detection.
        if ext != ".wav":
            raise ValueError("Audio validation requires the Mutagen dependency.")
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Corrupted or unsupported audio container.") from exc
    if not 0 < duration <= float(getattr(settings, "MAX_AUDIO_DURATION", 12 * 3600)):
        raise ValueError("The audio duration is invalid or exceeds the configured limit.")
    return MIME_BY_EXT[ext], round(duration, 3)


def enqueue(audio, kind, user, language=""):
    """Ajoute un job s'il n'en existe pas déjà un actif du même type."""
    if kind not in (TranscriptionJob.TRANSCRIBE, TranscriptionJob.DIARIZE):
        raise ValueError("Unknown audio job.")
    with transaction.atomic():
        active = (TranscriptionJob.objects.select_for_update().filter(audio=audio, kind=kind,
                  status__in=(TranscriptionJob.QUEUED, TranscriptionJob.RUNNING)).first())
        if active:
            return active, False
        return TranscriptionJob.objects.create(audio=audio, kind=kind, language=(language or "")[:16], requested_by=user), True


def _ensure_transcription(audio):
    return AudioTranscription.objects.get_or_create(audio=audio)[0]


def _write_segments(transcription, segments, user=None, replace=False):
    """Enregistre des segments normalisés sans écraser les corrections humaines."""
    if transcription.segments.exists() and not replace:
        return
    if replace:
        transcription.segments.all().delete()
    duration = float(transcription.audio.duration)
    items = []
    for pos, seg in enumerate(segments or []):
        try:
            start, end = round(float(seg["start"]), 3), round(float(seg["end"]), 3)
        except (KeyError, TypeError, ValueError):
            continue
        if not 0 <= start < end <= duration + .001:
            continue
        items.append(AudioSegment(transcription=transcription, order=pos, start=Decimal(str(start)), end=Decimal(str(end)),
                                  text=str(seg.get("text") or "")[:20000], updated_by=user))
    AudioSegment.objects.bulk_create(items)


def _local_whisper(job):
    """Exécute Whisper localement, importé à la demande pour garder l'installation légère."""
    try:
        import whisper
    except ImportError as exc:
        raise RuntimeError("Local Whisper is not installed. Install openai-whisper and ffmpeg, or configure WHISPER_MODE=external.") from exc
    model = whisper.load_model(getattr(settings, "WHISPER_MODEL", "base"))
    kwargs = {"fp16": False}
    if job.language:
        kwargs["language"] = job.language
    result = model.transcribe(job.audio.image.file.path, **kwargs)
    return {"text": result.get("text", ""), "language": result.get("language", ""), "segments": result.get("segments", [])}


def _external_whisper(job):
    """Adaptateur HTTP minimal pour un service Whisper privé.

    Contrat: POST application/octet-stream, en-têtes X-Annota-Language (optionnel)
    et Accept: application/json. Réponse JSON: {text, language, segments:[...]};
    aucun secret n'est stocké par Annota et l'URL est configurée côté serveur.
    """
    import json
    from urllib.request import Request, urlopen
    endpoint = getattr(settings, "WHISPER_EXTERNAL_URL", "")
    if not endpoint:
        raise RuntimeError("WHISPER_EXTERNAL_URL is required when WHISPER_MODE=external.")
    with open(job.audio.image.file.path, "rb") as source:
        data = source.read()
    headers = {"Content-Type": job.audio.content_type or "application/octet-stream", "Accept": "application/json"}
    if job.language:
        headers["X-Annota-Language"] = job.language
    request = Request(endpoint, data=data, headers=headers, method="POST")
    try:
        with urlopen(request, timeout=int(getattr(settings, "WHISPER_EXTERNAL_TIMEOUT", 3600))) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise RuntimeError("External Whisper service is unavailable or returned invalid data.") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("External Whisper service returned invalid JSON.")
    return {"text": str(payload.get("text") or ""), "language": str(payload.get("language") or ""),
            "segments": payload.get("segments") if isinstance(payload.get("segments"), list) else []}


def _run_diarization(job):
    try:
        from pyannote.audio import Pipeline
    except ImportError as exc:
        raise RuntimeError("Diarization requires pyannote.audio and a Hugging Face model token.") from exc
    token = getattr(settings, "PYANNOTE_AUTH_TOKEN", "")
    if not token:
        raise RuntimeError("PYANNOTE_AUTH_TOKEN is required for diarization.")
    pipeline = Pipeline.from_pretrained(getattr(settings, "PYANNOTE_MODEL", "pyannote/speaker-diarization-3.1"), use_auth_token=token)
    diarization = pipeline(job.audio.image.file.path)
    transcription = _ensure_transcription(job.audio)
    speakers = {}
    for turn, _, label in diarization.itertracks(yield_label=True):
        speaker, _ = AudioSpeaker.objects.get_or_create(audio=job.audio, external_id=str(label), defaults={"name": f"Speaker {len(speakers) + 1}"})
        speakers[str(label)] = speaker
        # Segments Whisper existants : attribuer le locuteur au chevauchement maximal.
        candidates = transcription.segments.filter(start__lt=turn.end, end__gt=turn.start)
        for seg in candidates:
            overlap = max(0, min(float(seg.end), float(turn.end)) - max(float(seg.start), float(turn.start)))
            old = getattr(seg, "_best_overlap", -1)
            if overlap > old:
                seg.speaker, seg._best_overlap = speaker, overlap
                seg.save(update_fields=["speaker"])
    return len(speakers)


def run(job):
    """Traite un job. À appeler dans un worker/commande, jamais dans une vue."""
    if job.status not in (TranscriptionJob.QUEUED, TranscriptionJob.RUNNING):
        return job
    job.status, job.started_at, job.error = TranscriptionJob.RUNNING, timezone.now(), ""
    job.save(update_fields=["status", "started_at", "error"])
    try:
        if job.kind == TranscriptionJob.DIARIZE:
            _run_diarization(job)
        else:
            mode = getattr(settings, "WHISPER_MODE", "disabled").lower()
            if mode == "local":
                result = _local_whisper(job)
            elif mode == "external":
                result = _external_whisper(job)
            else:
                raise RuntimeError("Automatic transcription is disabled. Configure WHISPER_MODE=local or external.")
            transcription = _ensure_transcription(job.audio)
            transcription.raw_text = str(result.get("text") or "")[:200000]
            # A corrected transcript is owned by the human editor and is never
            # silently replaced by a later automated pass.
            if not transcription.corrected_text:
                transcription.corrected_text = transcription.raw_text
            transcription.language = job.language or str(result.get("language") or "")[:16]
            transcription.detected_language = str(result.get("language") or "")[:16]
            transcription.engine, transcription.status, transcription.error = mode, AudioTranscription.READY, ""
            transcription.save()
            _write_segments(transcription, result.get("segments"), replace=False)
        job.status, job.finished_at = TranscriptionJob.DONE, timezone.now()
        job.save(update_fields=["status", "finished_at"])
    except Exception as exc:
        message = str(exc)[:500]
        job.status, job.error, job.finished_at = TranscriptionJob.FAILED, message, timezone.now()
        job.save(update_fields=["status", "error", "finished_at"])
        if job.kind == TranscriptionJob.TRANSCRIBE:
            t = _ensure_transcription(job.audio)
            t.status, t.error = AudioTranscription.FAILED, message
            t.save(update_fields=["status", "error", "updated_at"])
    return job
