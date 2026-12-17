# Tests v8 : nouveaux types d'annotation, modes de travail (annotation seule / suivi seul), suivi de l'avancement.
#   rm -f db.sqlite3 && python manage.py migrate && python manage.py seed_demo && PYTHONPATH=. python tools/test_v8.py
import os, io, json, zipfile, django
os.environ["DJANGO_SETTINGS_MODULE"] = "annota.settings"; django.setup()
from django.test.utils import setup_test_environment; setup_test_environment()
from django.test import Client
from django.core.cache import cache
from django.utils import timezone
from PIL import Image as P
from core.models import *
from core import services, tracking

cache.clear()
FAIL = []
def ok(c, m):
    print(("  OK  " if c else "ÉCHEC ") + m)
    if not c: FAIL.append(m)
def cl(u, p="demo1234"):
    c = Client(HTTP_HOST="localhost"); r = c.post("/api/login/", json.dumps({"username": u, "password": p}), content_type="application/json"); assert r.status_code == 200, r.content; return c
def post(c, url, d): return c.post(url, json.dumps(d), content_type="application/json")
def png(n, color):
    b = io.BytesIO(); P.new("RGB", (200, 100), color).save(b, "PNG"); b.seek(0); b.name = n; return b

A, R1 = cl("admin", "admin123"), cl("reviewer1")
ids = {u.username: u.id for u in User.objects.all()}

def new_project(name, data_type, task, labels, files=None, golden=None, **extra):
    d = {"name": name, "data_type": data_type, "task": task, "labels": json.dumps(labels), "annotators": [ids["ann1"]], "reviewers": [ids["reviewer1"]], **extra}
    r = A.post("/api/projects/", d); assert r.status_code == 200, r.content; pid = r.json()["id"]
    if files:
        payload = {"images": files}
        if golden: payload["golden"] = golden
        r = A.post(f"/api/projects/{pid}/images/", payload); assert r.status_code == 200, r.content
        A.post(f"/api/projects/{pid}/distribute/", {})
    return Project.objects.get(pk=pid), r.json() if files else None

def first_item(c, pid):
    return c.get(f"/api/projects/{pid}/next/").json()["item"]

print("Polygones")
g = io.BytesIO(json.dumps({"a.png": [{"label": "zone", "points": [[20, 10], [120, 10], [120, 80], [20, 80]]}]}).encode()); g.name = "g.json"
pp, st = new_project("Poly", "image", "polygon", ["zone"], [png("a.png", (10, 20, 30)), png("b.png", (40, 50, 60))], g, review_every="1")
ok(st["stats"]["golden"] == 1, "golden polygones importé (pixels → normalisé)")
gb = pp.images.get(original_name="a.png").golden_boxes[0]["points"]
ok(abs(gb[1][0] - 0.6) < 1e-6 and abs(gb[2][1] - 0.8) < 1e-6, "coordonnées du golden normalisées")
A1 = cl("ann1")
seen = set()
for _ in range(2):
    it = first_item(A1, pp.id)
    good = [{"label": "zone", "points": [[0.1, 0.1], [0.6, 0.1], [0.6, 0.8], [0.1, 0.8]]}]
    r = post(A1, f"/api/assignments/{it['id']}/submit/", {"boxes": good, "seconds": 30}); ok(r.status_code == 200, "polygone soumis")
    seen.add(it["id"])
r = post(A1, f"/api/assignments/{it['id']}/submit/", {"boxes": [{"label": "zone", "points": [[0, 0], [1, 1]]}]})
ok(r.status_code in (400, 409), "polygone à 2 points refusé")
s = services.annotator_scores(pp, User.objects.get(username="ann1"))
ok(s["gold_ok"] == 1, "golden polygone réussi (IoU ≥ 0,5)")
ok(services.poly_iou({"points": [[0, 0], [1, 0], [1, 1], [0, 1]]}, {"points": [[0, 0], [.5, 0], [.5, 1], [0, 1]]}) > .45, "IoU polygones ≈ 0,5")
for fmt in ("coco", "yoloseg", "json", "csv"):
    r = A.get(f"/api/projects/{pp.id}/export/?fmt={fmt}&golden=1&unreviewed=1&min_quality=0")
    ok(r.status_code == 200, f"export polygones {fmt}")
doc = json.loads(A.get(f"/api/projects/{pp.id}/export/?fmt=coco&golden=1").content)
ok(doc["annotations"] and len(doc["annotations"][0]["segmentation"][0]) == 8, "COCO : segmentation en pixels")
z = zipfile.ZipFile(io.BytesIO(b"".join(A.get(f"/api/projects/{pp.id}/export/?fmt=yoloseg&golden=1").streaming_content)))
ok(any(n.startswith("labels/") for n in z.namelist()), "YOLO-seg : fichiers labels/")

print("Points clés")
g = io.BytesIO(b"filename,label,x,y\nk.png,nose,100,50\n"); g.name = "g.csv"
kp, st = new_project("Keypoints", "image", "keypoint", ["nose", "eye"], [png("k.png", (1, 2, 3))], g)
it = first_item(A1, kp.id)
r = post(A1, f"/api/assignments/{it['id']}/submit/", {"boxes": [{"label": "nose", "x": 0.51, "y": 0.5}]}); ok(r.status_code == 200, "point soumis")
ok(services.annotator_scores(kp, User.objects.get(username="ann1"))["gold_ok"] == 1, "golden point réussi (distance ≤ 3 %)")
ok(not services.matches([{"label": "nose", "x": .9, "y": .9}], [{"label": "nose", "x": .5, "y": .5}], "image", "keypoint"), "point trop loin = raté")
ok(A.get(f"/api/projects/{kp.id}/export/?fmt=coco&golden=1").status_code == 200, "export points COCO")

print("Multi-labels (texte)")
txt = io.BytesIO(b"id,text\nt1,Great phone but expensive\nt2,Bad battery\n"); txt.name = "t.csv"
g = io.BytesIO(b"id,label\nt1,positive\nt1,price\n"); g.name = "g.csv"
ml, st = new_project("Tags", "text", "multilabel", ["positive", "negative", "price"], [txt], g)
ok(st["stats"]["golden"] == 1, "golden multi-labels importé")
it = first_item(A1, ml.id)
r = post(A1, f"/api/assignments/{it['id']}/submit/", {"boxes": [{"label": "price"}, {"label": "positive"}]}); ok(r.status_code == 200, "multi-labels soumis")
it2 = first_item(A1, ml.id)
r = post(A1, f"/api/assignments/{it2['id']}/submit/", {"boxes": []}); ok(r.status_code == 200, "aucun label accepté (multi-labels)")
ok(post(A1, f"/api/assignments/{it2['id']}/submit/", {"boxes": [{"label": "zzz"}]}).status_code in (400, 409), "label inconnu refusé")
ok(services.annotator_scores(ml, User.objects.get(username="ann1"))["gold_ok"] == 1, "golden multi-labels réussi (ordre indifférent)")
csvx = A.get(f"/api/projects/{ml.id}/export/?fmt=csv&golden=1&unreviewed=1&min_quality=0").content.decode("utf-8-sig")
ok("positive,negative,price" in csvx.splitlines()[0], "export CSV one-hot")

print("Transcription (image)")
g = io.BytesIO(json.dumps({"o.png": "STOP 50"}).encode()); g.name = "g.json"
tr, st = new_project("OCR", "image", "transcribe", [], [png("o.png", (9, 9, 9))], g)
it = first_item(A1, tr.id)
r = post(A1, f"/api/assignments/{it['id']}/submit/", {"boxes": [{"text": "stop  50"}]}); ok(r.status_code == 200, "transcription soumise")
ok(services.annotator_scores(tr, User.objects.get(username="ann1"))["gold_ok"] == 1, "golden transcription réussi (casse/espaces ignorés)")
ok(services.text_similarity("hello world", "hello wrld") > .9 and services.text_similarity("abc", "xyz") < .5, "similarité de textes")
ok(A.get(f"/api/projects/{tr.id}/export/?fmt=jsonl&golden=1").status_code == 200, "export transcription JSONL")

print("Annotation seule (sans revue)")
nr, _ = new_project("No review", "image", "detect", ["car"], [png(f"n{i}.png", (i, i, i)) for i in range(3)], review_every="0")
for _ in range(3):
    it = first_item(A1, nr.id)
    post(A1, f"/api/assignments/{it['id']}/submit/", {"boxes": [{"label": "car", "x": .1, "y": .1, "w": .2, "h": .2}]})
ok(not ReviewTask.objects.filter(assignment__image__project=nr).exists(), "aucune data envoyée au reviewer")
ok(post(A, f"/api/projects/{nr.id}/settings/", {"review_every": 0, "daily_target": 120, "daily_hours": 6}).status_code == 200, "réglages : objectifs du projet")
nr.refresh_from_db(); ok(nr.daily_target == 120 and float(nr.daily_hours) == 6, "objectifs enregistrés")

print("Suivi seul")
r = A.post("/api/projects/", {"name": "External CVAT work", "mode": "track", "data_type": "image", "labels": "[]", "annotators": [ids["ann1"], ids["ann2"]],
                               "reviewers": [ids["reviewer1"]]})
ok(r.status_code == 400, "suivi seul : volume cible obligatoire")
r = A.post("/api/projects/", {"name": "External CVAT work", "mode": "track", "data_type": "image", "labels": "[]", "annotators": [ids["ann1"], ids["ann2"]],
                               "reviewers": [ids["reviewer1"]], "target_items": "1000", "daily_target": "100", "daily_hours": "6"})
ok(r.status_code == 200, "projet en suivi seul créé (sans classes ni data)"); tp = r.json()["id"]
today = timezone.localdate()
r = post(A1, "/api/worklogs/save/", {"project": tp, "date": str(today), "hours": 6.5, "items": 140, "note": "batch 12"}); ok(r.status_code == 200, "annotateur : journée déclarée")
ok(post(A1, "/api/worklogs/save/", {"project": tp, "date": str(today + timezone.timedelta(days=1)), "hours": 2, "items": 3}).status_code == 400, "date future refusée")
ok(post(A1, "/api/worklogs/save/", {"project": tp, "hours": 30, "items": 3}).status_code == 400, "plus de 16 h refusé")
ok(post(A1, "/api/worklogs/save/", {"project": pp.id, "hours": 3, "items": 3}).status_code == 400, "déclaration refusée sur un projet annoté dans Annota")
log = WorkLog.objects.get(project_id=tp, user__username="ann1", source="manual")
ok(post(cl("reviewer2"), f"/api/worklogs/{log.id}/qc/", {"checked": 20, "correct": 18}).status_code == 403, "QC réservé au reviewer de l'annotateur")
ok(post(R1, f"/api/worklogs/{log.id}/qc/", {"checked": 200, "correct": 18}).status_code == 400, "QC : contrôlées ≤ déclarées")
ok(post(R1, f"/api/worklogs/{log.id}/qc/", {"checked": 20, "correct": 18, "status": "approved"}).status_code == 200, "reviewer : contrôle qualité 18/20")
ok(post(A1, "/api/worklogs/save/", {"project": tp, "hours": 5, "items": 10}).status_code == 409, "journée approuvée non modifiable")
st = A.get("/api/state/").json()
pr = next(p for p in st["projects"] if p["id"] == tp)
ok(pr["target"] == 1000 and pr["done"] == 140 and pr["qr"] == 90 and pr["mode"] == "track", "état : volume, fait et qualité du projet en suivi")
ok(any(w["id"] == log.id for w in A1.get(f"/api/worklogs/?project={tp}").json()["items"]) and any(w["id"] == log.id for w in R1.get(f"/api/worklogs/?project={tp}").json()["items"]), "listes des déclarations")
ok(not cl("reviewer2").get(f"/api/worklogs/?project={tp}").json()["items"], "reviewer : ne voit pas les déclarations des autres")

print("Performance / suivi de l'avancement")
r = post(A1, "/api/heartbeat/", {"project": pp.id, "seconds": 30}); ok(r.status_code == 200 and r.json()["seconds"] == 30, "pulsation : temps actif enregistré")
post(A1, "/api/heartbeat/", {"project": pp.id, "seconds": 5000})
ok(WorkLog.objects.get(project=pp, source="app", user__username="ann1").seconds == 120, "pulsation plafonnée à 90 s")
ok(post(cl("ann3"), "/api/heartbeat/", {"project": pp.id, "seconds": 30}).status_code == 403, "pulsation hors projet refusée")
d = A.get("/api/performance/?days=7").json()
ok(len(d["days"]) == 7 and d["rows"] and "forecast" in d and "alerts" in d, "admin : performance sur 7 jours")
me = next(r for r in d["rows"] if r["name"].startswith("Ahmed"))
ok(me["items"] >= 148 and me["hours"] >= 6.5, "annotateur : heures et data du jour additionnées (Annota + déclaré)")
ok(me["days"][-1]["items"] == me["items"] or me["days"][-1]["items"] > 0, "série journalière")
dt = A.get(f"/api/performance/?project={tp}").json()
row = next(r for r in dt["rows"] if r["name"].startswith("Ahmed"))
ok(row["qc"] == 90 and row["quality"] == 90 and row["per_hour"] == round(140 / 6.5, 1), "suivi seul : qualité QC et cadence/h")
ok(row["attainment"] == 140, "objectif journalier : 140 % (140 data / 100)")
ok(any(a["kind"] == "inactive" and "Youssef" in a["text"] for a in dt["alerts"]), "alerte : annotateur inactif")
fc = next(f for f in dt["forecast"] if f["id"] == tp)
ok(fc["remaining"] == 860 and fc["velocity"] == 20.0, "prévision : reste 860, vitesse 20/jour")
ok(len(A1.get("/api/performance/").json()["rows"]) == 1, "annotateur : voit uniquement ses chiffres")
rv = R1.get("/api/performance/").json()
ok({r["name"].split()[0] for r in rv["rows"]} <= {"Ahmed", "Youssef"}, "reviewer : uniquement ses annotateurs")
csvt = A.get("/api/performance/export/?days=7").content.decode("utf-8-sig")
ok(csvt.startswith("date,annotator,project,hours") and "External CVAT work" in csvt and "batch 12" in csvt, "feuille de temps CSV")
ok(post(A1, f"/api/worklogs/{log.id}/delete/", {}).status_code == 403, "journée approuvée non supprimable par l'annotateur")

print("\nTous les tests v8 passent." if not FAIL else f"\n{len(FAIL)} échec(s) : {FAIL}")
