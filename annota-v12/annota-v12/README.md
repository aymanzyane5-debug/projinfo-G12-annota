# Annota v12 — plateforme d'annotation (images, textes, audio) avec contrôle qualité et suivi des annotateurs

Une équipe annote des images avec des boîtes englobantes ; des reviewers contrôlent un échantillon de leur travail et
renvoient les erreurs en correction ; l'administrateur **exporte le jeu de données propre** (COCO, YOLO, Pascal VOC, CSV).
Interface = votre maquette `annota-maquette-design-v2.html`, branchée sur un back-end Django.

## 1. Démarrage rapide (poste de travail)
```bash
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo        # démo : détection de véhicules (facultatif)
python manage.py runserver        # http://127.0.0.1:8000
```
Démo : `admin / admin123` · `reviewer1`, `reviewer2`, `ann1`…`ann4` / `demo1234`.
Sans démo : `python manage.py createsuperuser` (rôle administrateur attribué automatiquement).

## 2. Mise en production
### Avec Docker (recommandé : PostgreSQL + HTTPS automatique)
```bash
cp .env.example .env              # renseigner DOMAIN, DB_PASSWORD, SECRET_KEY, ADMIN_*
docker compose up -d --build      # web (gunicorn) + PostgreSQL + Caddy (certificat HTTPS Let's Encrypt)
```
Le premier administrateur est créé au premier démarrage depuis `ADMIN_USERNAME` / `ADMIN_PASSWORD`. Le domaine doit pointer vers le serveur (ports 80/443 ouverts).
### Sans Docker
```bash
export DEBUG=0 SECRET_KEY=... ALLOWED_HOSTS=annota.exemple.com HTTPS=1 TRUST_PROXY=1 DATA_DIR=/var/lib/annota DATABASE_URL=postgres://...
python manage.py collectstatic --noinput && python manage.py migrate && python manage.py ensure_admin
gunicorn annota.wsgi:application --bind 127.0.0.1:8000 --workers 3 --timeout 180   # derrière nginx/Caddy en HTTPS
```
### Variables d'environnement
| Variable | Rôle |
|---|---|
| `DEBUG` | `1` (défaut, développement) / `0` en production (alors `SECRET_KEY` est obligatoire) |
| `SECRET_KEY` | clé secrète longue et aléatoire |
| `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` | domaines autorisés (`https://…` pour le second) |
| `HTTPS` / `TRUST_PROXY` | `1` si servi en HTTPS / derrière un reverse proxy (cookies sécurisés, HSTS) |
| `DATABASE_URL` | PostgreSQL recommandé ; SQLite par défaut |
| `DATA_DIR` | dossier des images, des miniatures, de la base SQLite et des sauvegardes (à monter en volume) |
| `ADMIN_URL` | chemin du site d'administration Django (défaut `django-admin/`, à changer en production) |
| `SESSION_HOURS`, `TIME_ZONE`, `LOG_LEVEL` | durée de session (12 h), fuseau horaire, niveau de journalisation |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `ADMIN_EMAIL` | premier administrateur (`ensure_admin`) |

### Sauvegarde et restauration
```bash
python manage.py backup           # → DATA_DIR/backups/annota-AAAAMMJJ-HHMMSS.zip (dump de la base + images)
# restauration sur une installation neuve :
python manage.py migrate && python manage.py loaddata dump.json   # puis copier le dossier media/ de l'archive dans DATA_DIR/media
```
Planifiez `backup` chaque nuit (cron) et copiez l'archive hors du serveur. `GET /healthz` sert à la supervision.

## 3. Guide par rôle
**Administrateur**
- **Accounts** : créer / modifier / désactiver les annotateurs et reviewers, réinitialiser un mot de passe.
- **New Project** : classes à annoter, consignes, images (fichiers ou `.zip`), golden standard, reviewers, annotateurs (reviewer au choix ou « Auto »).
- **Page d'un projet** — *Overview* : scores par annotateur, équipe (ajout/retrait, changement de reviewer) ·
  *Data* : toutes les images avec statut, filtres, recherche, visionneuse, import supplémentaire, renvoi d'une image en correction ·
  *Export* : jeu de données propre · *Settings* : réglages, consignes, nouvelles classes, pause / archivage, suppression.
- **Points** : valider ou rejeter un annotateur. **Activity** : journal (comptes, projets, imports, exports, décisions).

**Annotateur** (*My Work*) : consignes du projet, éditeur de boîtes — dessiner, cliquer pour sélectionner, déplacer, redimensionner par les poignées,
zoom — et raccourcis `1-9` classe · `Suppr` supprimer · `Entrée` valider · `flèches` déplacer · `+ − 0` zoom · `Échap`.
Les images renvoyées par un reviewer apparaissent **en premier**, avec son commentaire et les boîtes à corriger.

**Reviewer** : reçoit la dernière image de chaque série de N (6 par défaut) de **ses** annotateurs, avec le golden s'il existe.
`G` = Good, `B` = Not good (commentaire obligatoire), `← →` = naviguer. Une image « Not good » repart chez l'annotateur puis revient en re-contrôle.

## 3 bis. Nouveautés de cette version
- **Type de data** à la création d'un projet : **Images** (boîtes), **Texte** (repérer des mots, ex. mots offensifs : on surligne le mot et on choisit sa catégorie ; aucun surlignage = « rien à signaler »), **Audio** (proposé, mais import/annotation pas encore disponibles).
  Import texte : `.txt` (un texte par ligne), `.csv` (colonne `text`, `id` facultatif), `.json`, `.jsonl`, ou texte collé. Golden texte : CSV `id,label,mot` (ou `id,label,start,end`) — exemples dans `samples/`.
  Le score golden, la revue (Good / Not good) et l'export (JSON, JSONL, CSV) fonctionnent aussi pour les textes.
- **Annotateur** : 4 actions — *Annotate*, *Browse* (liste de ses data avec statut), *Submit*, *Skip*. Temps réel de session + nombre de data faites ; sur les tableaux : temps réel · nombre de data faites (et cadence/h).
- **Admin › Skipped & Rejected** : data passées (skip) ou non validées par un reviewer. Pour chacune (ou en lot) : *Reviewer* (il la corrige lui-même) ou *Annotator* (tableau avec **un score global par annotateur**, calculé sur tous ses projets).
- **Reviewer › Data to fix** : projets puis data à corriger ; une fois soumise, la data est validée.
- Migration : `python manage.py migrate` (0002). Pour voir la démo texte : `python manage.py seed_demo` (base neuve).

## 3 ter. Nouveautés de la v7
- **Type d'annotation** (à la création du projet, pour Images et Texte) : **Repérer** (boîtes pour les images, mots surlignés pour les textes, ex. mots offensifs) ou **Classer** (un seul label pour toute l'image ou tout le texte : offensif / non offensif, sentiment, thème…).
  Import identique ; golden de classification : CSV `id,label` (textes) ou `filename,label` (images) — ou JSON `{"id": "label"}`. Score golden, revue (Good / Not good), correction et export (CSV, JSON, JSONL) fonctionnent aussi pour la classification.
- **Flèches ◀ Previous / Next ▶** dans l'éditeur de l'annotateur (et touches ← →) : reporter une data difficile et passer à une plus simple, puis y revenir. Rien n'est soumis en naviguant ; la position (k / n) des data encore ouvertes est affichée.
- **Skip** : l'**admin et le reviewer de l'annotateur sont prévenus en même temps** (notification). Le bouton **« Skipped items file (CSV) »** (page *Skipped & Rejected* de l'admin, page *Data to fix* du reviewer) télécharge la liste des data passées (projet, data, annotateur, nombre de skips, date, prise en charge par). Le reviewer voit les data passées par ses annotateurs et peut cliquer **« Take it »** pour les annoter lui-même ; l'admin peut toujours les réaffecter.
- Démo : `seed_demo` crée aussi un projet « Offensive or Not (classification demo) ». Migration : `python manage.py migrate` (0003). Test : `tools/test_ui_classify.js`.

## 3 quater. Nouveautés de la v8
### Déroulement du projet (choisi à la création : « Workflow »)
| Déroulement | Pour quoi | Ce que fait Annota |
|---|---|---|
| **Annotate + review** | fonctionnement habituel | annotation dans Annota + échantillon toutes les N data pour le reviewer |
| **Annotate only** | annotation sans revue | annotation dans Annota, **aucun échantillon** envoyé au reviewer (qualité = golden) ; le reviewer garde les data passées (skip). Réglable ensuite (*Settings › Send samples to the reviewer*) |

### 4 nouveaux types d'annotation (en plus des boîtes, des mots repérés et de la classification)
| Type | Data | Éditeur | Golden (« bien annoté ») | Export |
|---|---|---|---|---|
| **Polygons** (segmentation) | images | clic = point · clic sur le 1er point / double-clic / Entrée = fermer · glisser = déplacer · coins déplaçables · Alt+clic = retirer un coin · Retour arrière = annuler le dernier point · Échap = annuler | mêmes objets, IoU ≥ 0,5 | COCO (segmentation), **YOLO-seg**, JSON, CSV |
| **Points** (points clés) | images | clic = point, glisser = déplacer, flèches | mêmes points à moins de 3 % de la taille de l'image | JSON, COCO (keypoints), CSV |
| **Tags** (multi-labels) | images, textes | touches 1-9 = cocher / décocher ; aucun tag = « rien ne s'applique » | exactement les mêmes tags | CSV **one-hot** (une colonne 0/1 par tag), JSON, JSONL |
| **Transcribe** (texte libre : OCR, légende, traduction, correction) | images, textes | zone de texte (+ catégorie facultative), Ctrl+Entrée = soumettre | similarité ≥ 90 % (casse et espaces ignorés) | CSV, JSON, JSONL |

Formats du golden : polygones `JSON {"img.jpg": [{"label", "points": [[x, y], …]}]}` ou CSV `img.jpg,label,x1 y1 x2 y2 …` · points CSV `img.jpg,label,x,y` · tags CSV `id,tag` (une ligne par tag) ou JSON `{"id": ["a", "b"]}` · transcription CSV `id,texte` ou JSON `{"id": "texte"}`. Coordonnées entre 0 et 1 ou en pixels.

### Suivi de l'avancement des annotateurs
- **Temps de travail réel** : l'éditeur envoie une pulsation toutes les 30 s tant que l'annotateur est actif (souris / clavier dans les 90 dernières secondes, onglet visible). Heures d'un jour = temps actif (ou temps passé sur les data) + heures déclarées (suivi seul).
- **Performance** (admin ; reviewer pour ses annotateurs) — filtres projet · annotateur · 7/14/30/90 jours ou dates libres :
  indicateurs (heures, data, cadence/h, temps moyen par data, qualité) · **data / heures / qualité par jour** (graphiques avec info-bulles et ligne d'objectif) ·
  **alertes** (qualité < 80 % sur ≥ 5 contrôles, objectif journalier < 70 %, inactif depuis 3 jours, projet en retard) ·
  **prévision de fin** par projet (vitesse sur 7 jours, date de fin prévue, data/jour nécessaires pour tenir l'échéance) ·
  tableau par annotateur (jours actifs, heures, data, data/h, temps/data, qualité golden / reviewer / contrôle des journées, moyenne/jour vs objectif, série de jours, dernière activité) avec **détail jour par jour** ·
  **carte d'activité** annotateurs × jours · onglet **Declared days** (contrôle qualité des journées déclarées) · **feuille de temps CSV** (une ligne par annotateur, projet et jour).
- **My Progress** (annotateur) : aujourd'hui vs objectifs, rythme (jours actifs, série, moyenne), qualité, ses graphiques par jour, détail par projet, **Log my work** pour les projets en suivi seul.
- **Objectifs** par projet (création et *Settings*) : data par jour et par annotateur, heures par jour ; échéance (*End date*) utilisée pour la prévision.
- **Alerte qualité** : l'admin est notifié (une fois par jour) quand le score reviewer d'un annotateur passe sous 80 % sur au moins 5 contrôles.
- Qualité d'un jour = contrôles réussis ÷ contrôles du travail fait ce jour-là (golden + verdicts du reviewer + contrôles des journées déclarées).
  Une correction (rework) n'est pas comptée comme une nouvelle data, mais son temps est compté.

### Démo et migration
`python manage.py migrate` (0004) puis, sur une base neuve, `python manage.py seed_demo` : en plus des projets v7, **Building Footprints** (polygones, avec revue),
**Product Review Tags** (tags, annotation seule), avec **14 jours d'historique** (Omar Benali, moins rigoureux et inactif depuis 4 jours, déclenche des alertes).

## 3 quinquies. Nouveautés de la v12

- **Balises temporelles (audio)** — nouveau type d'annotation « ⏱ Timestamps » pour les data audio : l'annotateur pose des balises `{classe, début, fin}` (secondes) sur une frise : bouton *Start here / End & add tag*, glisser sur la frise, bords redimensionnables, champs numériques, raccourcis (1-9 classe, Espace lecture, S / E / A, Suppr, flèches). Validation côté serveur (classe connue, fin > début, fin ≤ durée). Golden Standard CSV `filename,label,start,end` ou JSON ; correspondance = même classe et recouvrement temporel (IoU) ≥ 0,5. Exports CSV / JSON / JSONL. Le serveur répond maintenant aux requêtes HTTP *Range* pour l'audio (déplacement dans l'enregistrement).
- **Consensus** — option *Consensus* sous *Daily targets* (Nouveau projet) et dans *Settings* : nombre d'annotateurs par data (2-10, défaut 3), part des data en consensus (défaut 100 %), seuil de similarité (défaut 50 %), consensus minimum (défaut 66 %). Les annotateurs travaillent à l'aveugle sur les mêmes data. Calcul selon la méthode HumanSignal : similarité par paire binarisée (exacte pour classification / tags ; IoU, distance ou similarité de texte comparées au seuil pour les autres tâches) ; **consensus = plus grand groupe d'annotateurs d'accord ÷ nombre d'annotateurs** (A=B≠C → 67 %, tous différents → 33 %). Barre admin **Consensus** : résultat par data, annotation de chacun, matrice de similarité, boutons **Validée** / **Non validée** ; après *Non validée* : **Send to Reviewer** (le reviewer traite la data dans sa section *Consensus*) ou **Send to Annotator** (liste des annotateurs disponibles + classement par points ; l'annotateur choisi réannote, puis son reviewer contrôle). Les data en consensus ne passent pas par l'échantillonnage reviewer.
- **Workflow** — seuls *Annotate + review* reste disponible.
- **Login** — icône œil pour afficher / masquer le mot de passe.
- **Data Validated / Exported** (dernière barre admin) — choix d'un projet : data validées par un reviewer (ou par consensus) et data conformes au Golden Standard ; bouton **Export This Data** (CSV / JSON / … selon le type).
- **Reviewer** — nouvelle section **Consensus**, distincte de *Data to fix*, pour les data envoyées par l'admin après un consensus insuffisant.
- Correctif : la barre Submit des audios « Classify / Tags » utilisait à tort le circuit de transcription.

## 4. Règles de qualité
- **Score review** = images validées ÷ images envoyées, au premier contrôle (une correction ne l'efface pas).
- **Score golden** = golden bien annotés ÷ golden de l'annotateur ; jugé sur sa **première** soumission. « Bien annoté » = toutes les boîtes retrouvées
  (même classe, IoU ≥ 0,5), aucune en trop ni oubliée.
- **Qualité finale** = moyenne des scores disponibles. **Points** = 1 par image annotée + 5 par golden réussi + 5 par image validée.

## 5. Export du jeu de données propre
Sont exportées : les images **validées** par un reviewer (y compris après correction), le **golden** (vérité terrain, option), et — option — les images
**non contrôlées** d'annotateurs dont la qualité finale ≥ seuil (80 % par défaut). Jamais exportées : images en attente de contrôle, à corriger, non annotées.
Formats : **COCO JSON** · **YOLO** (zip : `labels/`, `classes.txt`, `data.yaml`, images en option) · **Pascal VOC** (zip : XML) · **CSV**.

**Format du golden** (CSV, une ligne par objet, valeurs entre 0 et 1 ou en pixels) :
```
filename,label,x,y,width,height
road_000.jpg,camion,0.10,0.35,0.30,0.25
```
ou JSON `{"road_000.jpg": [{"label": "camion", "x": 0.1, "y": 0.35, "w": 0.3, "h": 0.25}]}`.

## 6. Sécurité et robustesse intégrées
Images jamais servies directement : accès contrôlé par rôle et par affectation (`/img/<id>/`, miniatures en cache) · blocage après 5 échecs de connexion (15 min) ·
mots de passe contrôlés (8 caractères min., ni courants ni numériques) · sessions de 12 h, déconnexion globale, comptes désactivables · cookies sécurisés, HSTS, protection CSRF, anti-clickjacking ·
import : types d'image vérifiés, doublons ignorés (SHA-1), orientation EXIF corrigée, archives ZIP protégées · journal d'activité · noms et commentaires échappés (pas d'injection HTML) ·
aucune donnée de démonstration en production (`seed_demo` est manuel).

## 7. Tests

`tools/test_v12.py` couvre la v12 (balises temporelles, calcul du consensus, parcours Admin / Annotateur / Reviewer, données validées, Range audio).
v8 : `tools/test_v8.py` (API, 57 contrôles : nouveaux types, modes, déclarations, contrôle qualité, performance, feuille de temps) et `tools/test_ui_v8.js` (interface dans jsdom, 60 contrôles : Performance, nouveau projet, suivi seul, éditeurs polygones et tags, My Progress, contrôle des journées). Même commande que les tests ci-dessous.
`tools/test_api.py` (API, 52 contrôles) et `tools/test_ui.js` (interface complète dans jsdom, 59 contrôles : comptes, import réel d'images, éditeur, correction, export).
Voir l'en-tête de chaque fichier pour la commande. **Attention (v12) : `core/frontend/app.html` est édité directement ; ne lancez plus `tools/build_frontend.py`, qui écraserait les évolutions récentes.** Ancien rôle de ce script : il régénère `core/frontend/app.html` depuis la maquette (`frontend_src/`) et les scripts `tools/annota-api.js` + `tools/annota-v8.js`.

Tests audio dédiés :
```bash
PYTHONPATH=. python tools/test_audio.py
```
Ces tests vérifient import réel WAV, métadonnées, droits du fichier privé, jobs asynchrones, locuteurs, segments et validations. Whisper, Whisper externe et pyannote nécessitent leurs modèles/services locaux et ne sont pas simulés dans les tests audio sans dépendance.

## 8. Module audio, Whisper et diarisation

### Formats et import
- Formats acceptés : WAV, MP3, M4A, FLAC, OGG.
- Import individuel ou `.zip`, taille maximale configurable avec `MAX_AUDIO_UPLOAD_SIZE` (250 Mo par fichier par défaut).
- `mutagen` vérifie le conteneur compressé et la durée; les WAV sont aussi vérifiés par la bibliothèque standard Python.
- Les fichiers sont conservés dans `MEDIA_ROOT` et servis uniquement par `/img/<id>/` après contrôle d'affectation/rôle.

### Interface
- Lecteur HTML5 avec progression, pause, reprise, arrêt, volume, vitesse, lecture de segments et ajout/modification/fusion/division/suppression.
- Transcription brute vs texte corrigé conservés séparément.
- Les locuteurs peuvent être créés et réattribués manuellement. Les segments sont indépendants des locuteurs.

### Whisper local
```bash
pip install openai-whisper
# Installer aussi ffmpeg sur le système
set WHISPER_MODE=local
set WHISPER_MODEL=base
python manage.py process_transcriptions --once
```
`base` convient aux tests et à une faible capacité GPU/CPU. Pour des archives plus précises, choisir `small`, `medium` ou `large-v3` selon les ressources. Le traitement n'est jamais lancé dans une requête HTTP.

### Service Whisper externe
```bash
set WHISPER_MODE=external
set WHISPER_EXTERNAL_URL=https://service-interne.exemple/transcribe
set WHISPER_EXTERNAL_TIMEOUT=3600
```
Le service reçoit le contenu octet du fichier avec `Content-Type` audio et renvoie JSON : `{text, language, segments:[{start,end,text}]}`. Aucune clé secrète n'est stockée en base.

### Diarisation pyannote
```bash
pip install pyannote.audio
set PYANNOTE_AUTH_TOKEN=hf_...
set PYANNOTE_MODEL=pyannote/speaker-diarization-3.1
python manage.py process_transcriptions --once
```
Un compte Hugging Face, l'acceptation des conditions des modèles et un jeton d'accès peuvent être nécessaires. Les licences et capacités GPU doivent être vérifiées avant usage. Aucun locuteur n'est inventé : en cas d'incertitude, les segments restent « Unknown ».

### Worker asynchrone
Chaque clic crée un `TranscriptionJob` unique par fichier/type. Le worker gère les jobs en série :
```bash
python manage.py process_transcriptions
```
En production, exécuter ce processus comme service distinct ou remplacer ultérieurement son cœur par Celery/Redis sans modifier les API HTTP.

## 9. Limites connues — à savoir avant l'usage réel
- Images : boîtes, polygones, points, classification, tags, transcription (pas de masques pixel par pixel, pas de squelettes reliant les points, pas de vidéo). Texte : mots repérés, classification, tags, transcription (pas de relations entre mots). Audio : pas encore.
- `tools/test_ui.js` (v7) contient des attentes qui ne sont plus à jour depuis la v7 (ex. « image(s) » au lieu de « item(s) ») : ses 6 échecs existaient déjà sur la v7 d'origine.
- Pas d'envoi d'e-mails : le mot de passe oublié passe par l'administrateur (« Accounts › Reset password »). Pas de connexion unique (SSO) ni d'A2F.
- Le blocage des connexions est mémorisé par processus : avec plusieurs workers, la limite effective est multipliée (utiliser un cache partagé, ex. Redis, pour un blocage strict).
- Fichiers Docker/Caddy fournis mais non exécutés dans l'environnement de développement de cette version : faire un premier essai sur un serveur de test.
- Interface en anglais (celle de la maquette). Un import `.zip` unique est envoyé en une requête : le découper en lots de quelques centaines d'images (limite Caddy 2 Go, `DATA_UPLOAD`).
- Testé avec des centaines d'images ; pour des dizaines de milliers, prévoir PostgreSQL, un stockage rapide et d'ajuster les workers gunicorn.
