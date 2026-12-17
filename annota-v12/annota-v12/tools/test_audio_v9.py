"""Smoke test audio v9 (base neuve recommandée, après seed_demo).

PYTHONPATH=. DEBUG=1 python tools/test_audio_v9.py
"""
import io
import json
import os
import wave
from unittest.mock import patch

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "annota.settings")
import django
django.setup()

from django.test import Client
from django.test.utils import override_settings
from core import audio
from core.models import Assignment, AudioFile, AudioSegment, AudioTranscription, Project, TranscriptionJob, User


def wav(seconds=1):
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(8000)
        f.writeframes(b"\x00\x00" * 8000 * seconds)
    out.seek(0); out.name = "call.wav"
    return out


def login(username, password):
    c = Client(HTTP_HOST="localhost")
    response = c.post("/api/login/", json.dumps({"username": username, "password": password}), content_type="application/json")
    assert response.status_code == 200, response.content
    return c


def post(client, url, body):
    return client.post(url, json.dumps(body), content_type="application/json")


admin, annotator = login("admin", "admin123"), login("ann1", "demo1234")
ids = {u.username: u.id for u in User.objects.all()}
created = admin.post("/api/projects/", {"name": "Audio v9 test", "data_type": "audio", "task": "transcribe", "labels": "[]",
                                        "annotators": [ids["ann1"]], "reviewers": [ids["reviewer1"]], "review_every": 0})
assert created.status_code == 200, created.content
project_id = created.json()["id"]
uploaded = admin.post(f"/api/projects/{project_id}/images/", {"images": [wav()]})
assert uploaded.status_code == 200 and uploaded.json()["stats"]["added"] == 1, uploaded.content
assert admin.post(f"/api/projects/{project_id}/distribute/", {}).status_code == 200

item = annotator.get(f"/api/projects/{project_id}/next/").json()["item"]
assert item["kind"] == "audio" and .9 < item["duration"] < 1.1 and item["url"].startswith("/img/")
assert annotator.get(item["url"]).status_code == 200
other = login("ann2", "demo1234")
assert other.get(item["url"]).status_code == 404

detail = annotator.get(f"/api/assignments/{item['id']}/audio/")
assert detail.status_code == 200 and detail.json()["duration"] > .9
queued = post(annotator, f"/api/assignments/{item['id']}/audio/transcribe/", {"language": "en"})
assert queued.status_code == 200 and queued.json()["queued"]
assert not post(annotator, f"/api/assignments/{item['id']}/audio/transcribe/", {"language": "en"}).json()["queued"]
assert post(annotator, f"/api/assignments/{item['id']}/audio/save/", {"segments": [{"start": 0, "end": 2, "text": "bad"}]}).status_code == 400
saved = post(annotator, f"/api/assignments/{item['id']}/audio/save/", {"corrected_text": "Human correction", "language": "en",
             "segments": [{"start": 0, "end": .5, "text": "Hello", "speaker_id": None}, {"start": .5, "end": 1, "text": "World", "speaker_id": None}]})
assert saved.status_code == 200, saved.content
speaker = post(annotator, f"/api/assignments/{item['id']}/audio/speakers/", {"name": "Speaker 1"})
assert speaker.status_code == 200

asset = AudioFile.objects.get(image__assignment__id=item["id"])
job = TranscriptionJob.objects.get(pk=queued.json()["id"])
with override_settings(WHISPER_MODE="local"), patch("core.audio._local_whisper", return_value={"text": "Automatic source", "language": "en", "segments": []}):
    audio.run(job)
transcript = AudioTranscription.objects.get(audio=asset)
assert job.status == TranscriptionJob.DONE and transcript.raw_text == "Automatic source" and transcript.corrected_text == "Human correction"
assert AudioSegment.objects.filter(transcription=transcript).count() == 2  # no overwrite of manual segmentation

submitted = post(annotator, f"/api/assignments/{item['id']}/submit/", {"boxes": [{"text": "Human correction"}], "seconds": 5})
assert submitted.status_code == 200, submitted.content
exported = admin.get(f"/api/projects/{project_id}/export/?fmt=json&golden=0&unreviewed=1&min_quality=0")
assert exported.status_code == 200 and b'"segments"' in exported.content and b'Human correction' in exported.content
print("Audio v9 tests passed.")
