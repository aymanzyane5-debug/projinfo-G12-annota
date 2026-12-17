# Rapport d'audit Annota v9

## Périmètre et méthode
Audit réalisé sur le dépôt existant Annota v8, avec sauvegarde de la base avant migration, puis migration additive `0006_audio_workflow` et tests sur bases SQLite fraîches. Les tests externes Whisper/pyannote sont préparés avec des mocks/adaptateurs; les moteurs réels restent optionnels.

| Fonctionnalité | État initial | Correction | Résultat du test |
|---|---|---|---|
| Annotation image | À vérifier | EXIF normalisé, dimensions après rotation corrigées, workflow et coordonnées vérifiés | Testé par `test_api.py` et `test_v8.py` |
| Annotation texte | À vérifier | Imports CSV/JSON/JSONL/TXT, classification, multi-label, entités, transcription conservés et validés côté backend | Testé par `test_api.py` et `test_v8.py` |
| Annotation audio | À développer | Import WAV/MP3/M4A/FLAC/OGG, métadonnées Mutagen, affectation, lecteur HTML5, segments et locuteurs | `test_audio.py` passe |
| Transcription | À développer | Jobs asynchrones, Whisper local/externe, brut/corrigé séparés, détection langue, prévention doublons | Adapter intégré; test de jobs/segments passe; moteur réel non disponible en CI |
| Segmentation | À développer | API création/suppression/fusion/validation; temps et durée contrôlés; interface complète | `test_audio.py` passe |
| Diarisation | À développer | Job indépendant pyannote, attribution par chevauchement, locuteurs éditables; Unknown par défaut | Adaptateur intégré; test réel dépend de token/licence |
| Authentification | À vérifier | Login, sessions, blocage, mots de passe et déconnexion globale conservés | `test_api.py` passe |
| Permissions | À vérifier | Rôles backend, affectation, reviewer, admin et fichiers privés vérifiés | `test_api.py` passe |
| Statistiques | À vérifier | Worklogs, performances, objectifs, qualité, productivité conservés | `test_v8.py` passe |
| Exports | À vérifier | COCO, YOLO, VOC, CSV, JSON/JSONL conservés; export audio étendu aux segments | `test_api.py`, `test_v8.py`; export audio code vérifié |

## Fichiers principaux modifiés
- `core/models.py`, `core/migrations/0006_audio_workflow.py` : modèle audio complet.
- `core/views.py` : imports audio vérifiés, API audio/segments/locuteurs/jobs, EXIF corrigé.
- `core/audio.py` : validation, Whisper local/externe, pyannote et worker sans HTTP bloquant.
- `core/management/commands/process_transcriptions.py` : traitement asynchrone hors requêtes HTTP.
- `core/exports.py` : métadonnées, texte brut/corrigé et segments ajoutés aux exports audio.
- `core/urls.py`, `core/admin.py` : routes/API/admin audio.
- `tools/annota-v8.js`, `tools/annota-api.js`, `core/frontend/app.html` : interface audio et reconstruction frontend.
- `README.md`, `.env.example`, `requirements.txt` : documentation et dépendances Mutagen.
- `tools/test_audio.py` : tests backend audio dédiés.

## Sécurité
Les fichiers privés restent derrière `/img/<id>/` avec contrôle utilisateur/affectation/reviewer/admin. Les imports vérifient extension, signature et taille. Les segments et locuteurs sont contrôlés côté backend. Les mots de passe, CSRF, cookies, sessions et blocage de connexion sont conservés.

## Dépendances externes
- Whisper local : `openai-whisper` + `ffmpeg`, modèles téléchargés au premier usage.
- Whisper externe : endpoint privé HTTPS configurable, aucune clé intégrée au dépôt.
- pyannote : paquet `pyannote.audio`, compte/licence Hugging Face, jeton d'accès et matériel compatibles.

## Résultats cumulés
- Django check : sans erreur.
- Migration drift : aucune migration manquante.
- `tools/test_api.py` : tous les contrôles passent sur base fraîche.
- `tools/test_v8.py` : tous les contrôles passent sur base fraîche.
- `tools/test_audio.py` : tous les contrôles audio dédiés passent.

Cette livraison ne prétend pas avoir exécuté un modèle Whisper ou pyannote réel dans l'environnement absent de ces modèles/licences; les intégrations sont testables réellement dès configuration des dépendances externes.
