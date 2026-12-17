# Test API de bout en bout. Depuis la racine :
#   rm -f db.sqlite3 && python manage.py migrate && python manage.py seed_demo && PYTHONPATH=. python tools/test_api.py
import os, io, json, zipfile, tempfile, django
os.environ["DJANGO_SETTINGS_MODULE"] = "annota.settings"; django.setup()
from django.test.utils import setup_test_environment; setup_test_environment()
from django.test import Client
from django.core.cache import cache
from django.core.management import call_command
from PIL import Image as P
from core.models import *
from core import services

HOST = "localhost"
def cl(u, p="demo1234"):
    c = Client(HTTP_HOST=HOST); r = c.post("/api/login/", json.dumps({"username": u, "password": p}), content_type="application/json"); assert r.status_code == 200, (u, r.content); return c
J = lambda c, u, d: c.post(u, json.dumps(d), content_type="application/json")
def ok(c, m):
    print(("  OK  " if c else "ÉCHEC ") + m)
    if not c: raise SystemExit(1)
BOX = [{"label": "voiture", "x": .1, "y": .1, "w": .2, "h": .2}]
ac = cl("admin", "admin123"); p = Project.objects.get(name__startswith="Vehicle")

print("== Images privées")
c1 = cl("ann1"); it = c1.get(f"/api/projects/{p.id}/next/").json()["item"]
ok(it["url"].startswith("/img/") and "media" not in it["url"], "l'API ne donne que des URL contrôlées (/img/<id>/)")
ok(c1.get(it["url"]).status_code == 200 and c1.get(it["url"])["Content-Type"] == "image/jpeg", "l'annotateur voit l'image qui lui est assignée")
other = Image.objects.exclude(assignment__annotator__username="ann1").first()
ok(c1.get(f"/img/{other.id}/").status_code == 404, "…mais pas celle d'un autre annotateur")
ok(Client(HTTP_HOST=HOST).get(it["url"]).status_code == 401 and ac.get(f"/img/{other.id}/").status_code == 200, "anonyme refusé, admin autorisé")
ok(Client(HTTP_HOST=HOST).get("/private-media/images/").status_code == 404, "aucun accès direct au dossier des images")

print("== Boucle de correction (rework)")
for i in range(6):
    it = c1.get(f"/api/projects/{p.id}/next/").json()["item"]; a = Assignment.objects.get(pk=it["id"])
    ok_ = J(c1, f"/api/assignments/{it['id']}/submit/", {"boxes": a.image.golden_boxes if a.image.is_golden else BOX, "seconds": 5}).status_code == 200
t1 = ReviewTask.objects.get(assignment__annotator__username="ann1", attempt=1, assignment__image__project=p); target = t1.assignment
rc = cl("reviewer1")
ok(J(rc, f"/api/reviews/{t1.id}/", {"verdict": "bad", "comment": ""}).status_code == 400, "« Not good » sans commentaire refusé")
ok(J(rc, f"/api/reviews/{t1.id}/", {"verdict": "bad", "comment": "Box too large"}).status_code == 200, "« Not good » avec commentaire")
nx = c1.get(f"/api/projects/{p.id}/next/").json()["item"]
ok(nx["rework"] and nx["comment"] == "Box too large" and nx["boxes"] == target.boxes and nx["id"] == target.id, "l'image revient en premier chez l'annotateur avec le commentaire et ses boîtes")
ok(J(c1, f"/api/assignments/{target.id}/submit/", {"boxes": [{"label": "camion", "x": .2, "y": .2, "w": .3, "h": .3}], "seconds": 9}).status_code == 200, "correction envoyée")
t2 = ReviewTask.objects.get(assignment=target, attempt=2)
rv = rc.get("/api/state/").json()["reviews"]["0"]
ok(any(x["id"].endswith("-2") and x["attempt"] == 2 for x in rv), "le reviewer reçoit un re-contrôle (tentative 2)")
ok(J(rc, f"/api/reviews/{t1.id}/", {"verdict": "good"}).status_code == 409, "l'ancien verdict ne peut plus être modifié après correction")
J(rc, f"/api/reviews/{t2.id}/", {"verdict": "good"})
target.refresh_from_db(); ok(services.image_status(Assignment.objects.prefetch_related("reviews").get(pk=target.pk)) == "validated", "après re-contrôle : image « validated »")
sc = services.annotator_scores(p, User.objects.get(username="ann1"))
ok(sc["sent"] == 1 and sc["valid"] == 0, "score review = 1er contrôle uniquement (0/1), la correction ne l'efface pas")

print("== Export des données propres")
res = {}
for fmt in ("coco", "yolo", "voc", "csv"):
    r = ac.get(f"/api/projects/{p.id}/export/?fmt={fmt}&images=1"); ok(r.status_code == 200 and "attachment" in r["Content-Disposition"], f"export {fmt} téléchargeable ({r['Content-Disposition'].split('=')[1]})")
    res[fmt] = b"".join(r.streaming_content) if r.streaming else r.content
n_gold, n_val = p.images.filter(is_golden=True).count(), 1
coco = json.loads(res["coco"])
ok(len(coco["images"]) == n_gold + n_val and [c["name"] for c in coco["categories"]] == ["voiture", "camion", "moto"], f"COCO : {n_gold} golden + {n_val} validée, 3 catégories")
im = coco["images"][0]; db = Image.objects.get(pk=im["id"]); b0 = (db.golden_boxes if db.is_golden else db.assignment.boxes)[0]
an = next(a for a in coco["annotations"] if a["image_id"] == im["id"])
ok(an["bbox"] == [round(b0["x"] * db.width, 2), round(b0["y"] * db.height, 2), round(b0["w"] * db.width, 2), round(b0["h"] * db.height, 2)] and (im["width"], im["height"]) == (db.width, db.height), "COCO : boîtes en pixels, cohérentes avec l'image")
z = zipfile.ZipFile(io.BytesIO(res["yolo"])); names = z.namelist()
ok("classes.txt" in names and "data.yaml" in names and sum(n.startswith("labels/") for n in names) == n_gold + n_val and sum(n.startswith("images/") for n in names) == n_gold + n_val, "YOLO : classes, data.yaml, labels et images")
line = z.read(next(n for n in names if n.startswith("labels/") and z.read(n))).decode().split()[0:5]
ok(len(line) == 5 and 0 <= int(line[0]) < 3 and all(0 <= float(v) <= 1 for v in line[1:]), "YOLO : « classe cx cy w h » normalisé")
zv = zipfile.ZipFile(io.BytesIO(res["voc"])); ok(sum(n.startswith("Annotations/") for n in zv.namelist()) == n_gold + n_val and b"<xmin>" in zv.read(next(n for n in zv.namelist() if n.startswith("Annotations/"))), "Pascal VOC : un XML par image")
ok(res["csv"].decode("utf-8-sig").splitlines()[0] == "image,width,height,label,x,y,w,h,status,annotator", "CSV : en-têtes")
pv = ac.get(f"/api/projects/{p.id}/export/preview/?unreviewed=1&min_quality=0").json()
pv0 = ac.get(f"/api/projects/{p.id}/export/preview/").json()
ok(pv["selected"] > pv0["selected"] and pv0["rework"] == 0 and pv0["validated"] == 1, f"aperçu : {pv0['selected']} sélectionnées par défaut, {pv['selected']} avec les non-contrôlées")
ok(cl("ann1").get(f"/api/projects/{p.id}/export/?fmt=coco").status_code == 403, "export réservé à l'admin")
# image en rework exclue
J(rc, f"/api/reviews/{t2.id}/", {"verdict": "bad", "comment": "still wrong"})
ok(ac.get(f"/api/projects/{p.id}/export/preview/").json()["validated"] == 0, "une image repassée en « Not good » sort de l'export")

print("== Navigateur de données + renvoi en correction par l'admin")
d = ac.get(f"/api/projects/{p.id}/data/?status=rework").json(); ok(d["total"] == 1 and d["items"][0]["comment"] == "still wrong", "filtre « rework » + commentaire")
d = ac.get(f"/api/projects/{p.id}/data/?size=10&page=2").json(); ok(d["pages"] == 4 and len(d["items"]) == 10 and d["counts"]["all"] == 36, "pagination (36 images, pages de 10)")
done = Assignment.objects.filter(image__project=p, annotated_at__isnull=False, rework=False, annotator__username="ann1").first()
ok(J(ac, f"/api/assignments/{done.id}/reopen/", {"comment": ""}).status_code == 400, "renvoi en correction sans motif refusé")
ok(J(ac, f"/api/assignments/{done.id}/reopen/", {"comment": "Missing motorcycle"}).status_code == 200 and "sent back" in c1.get("/api/state/").json()["notifs"][0][0], "l'admin renvoie une image ; l'annotateur est notifié")

print("== Import par lots, ZIP, doublons, EXIF, répartition")
ids = {u.username: u.id for u in User.objects.all()}
r = ac.post("/api/projects/", {"name": "Parking2", "labels": json.dumps(["camion", "moto"]), "annotators": [ids["ann3"], ids["ann4"]], "reviewers": [ids["reviewer2"]], "instructions": "Box every vehicle."})
ok(r.status_code == 200, "projet créé sans image (import séparé)"); q = Project.objects.get(name="Parking2"); ok(q.instructions == "Box every vehicle.", "consignes enregistrées")
def img(color, size=(300, 200), fmt="JPEG", exif=None):
    b = io.BytesIO(); im = P.new("RGB", size, color); kw = {}
    if exif: e = im.getexif(); e[0x0112] = exif; kw["exif"] = e
    im.save(b, fmt, **kw); return b.getvalue()
def f(name, data): b = io.BytesIO(data); b.name = name; return b
zb = io.BytesIO()
with zipfile.ZipFile(zb, "w") as z_:
    z_.writestr("lot/c.jpg", img((10, 200, 10))); z_.writestr("lot/d.jpg", img((10, 10, 200))); z_.writestr("__MACOSX/x.jpg", b"junk"); z_.writestr("lot/.hidden.jpg", img((1, 2, 3))); z_.writestr("lot/readme.txt", b"x")
zb.name = "batch.zip"; zb.seek(0)
A = img((200, 10, 10))
gold = f("g.csv", b"filename,label,x,y,w,h\na.jpg,camion,30,20,90,60\nb.png,inconnue,1,1,2,2\n")
r = ac.post(f"/api/projects/{q.id}/images/", {"images": [f("a.jpg", A), f("b.png", img((50, 50, 50), fmt="PNG")), f("a_copy.jpg", A), f("note.txt", b"hello"), f("exif.jpg", img((90, 90, 0), exif=6)), zb], "golden": gold}).json()
s = r["stats"]; ok(s["added"] == 5 and s["duplicates"] == 1 and s["skipped"] == 1 and s["golden"] == 2, "lot : 5 ajoutées (dont zip), 1 doublon, 1 fichier invalide ignorés " + str(s))
ex = Image.objects.get(project=q, original_name="exif.jpg"); ok((ex.width, ex.height) == (200, 300), "photo EXIF pivotée : dimensions réelles 200×300")
g = Image.objects.get(project=q, original_name="a.jpg"); ok(g.is_golden and abs(g.golden_boxes[0]["x"] - 0.1) < 1e-9 and abs(g.golden_boxes[0]["w"] - 0.3) < 1e-9, "golden en pixels converti en coordonnées normalisées")
ok(Image.objects.get(project=q, original_name="b.png").is_golden and Image.objects.get(project=q, original_name="b.png").golden_boxes == [], "golden sans classe valide = image sans objet")
ok(r["unassigned"] == 5 and ac.post(f"/api/projects/{q.id}/distribute/").json()["distributed"] == 5, "répartition lancée séparément")
cnt = sorted(a.assignments.filter(image__project=q).count() for a in User.objects.filter(memberships__project=q)); ok(cnt == [2, 3], "répartition équitable " + str(cnt))

print("== Réglages, pause, suppression")
S = lambda **k: J(ac, f"/api/projects/{q.id}/settings/", k)
ok(S(add_labels=["bus", "<b>x</b>"]).status_code == 200 and "bus" in Project.objects.get(pk=q.id).label_list and "<" not in Project.objects.get(pk=q.id).labels, "ajout de classes (nettoyées)")
c3 = cl("ann3"); ok(c3.get(f"/api/projects/{q.id}/next/").json()["item"] is not None, "projet actif : image fournie")
S(state="paused"); it3 = c3.get(f"/api/projects/{q.id}/next/").json()
ok(it3["item"] is None and it3["closed"] == "paused", "projet en pause : plus d'image fournie")
aid = Assignment.objects.filter(annotator__username="ann3", image__project=q).first().id
ok(J(c3, f"/api/assignments/{aid}/submit/", {"boxes": []}).status_code == 403, "projet en pause : soumission refusée"); S(state="active")
ok(S(review_every="abc").status_code == 400 and S(review_every=3).status_code == 200, "fréquence de contrôle validée")
path = Image.objects.filter(project=q).first().file.path
ok(J(ac, f"/api/projects/{q.id}/delete/", {"confirm": "nope"}).status_code == 400 and os.path.exists(path), "suppression refusée sans le nom exact")
ok(J(ac, f"/api/projects/{q.id}/delete/", {"confirm": "Parking2"}).status_code == 200 and not os.path.exists(path) and not Project.objects.filter(name="Parking2").exists(), "projet supprimé avec ses fichiers")

print("== Classification (texte), skip notifié à l'admin et au reviewer, flèches, fichier CSV, prise en charge")
r = ac.post("/api/projects/", {"name": "Tox", "data_type": "text", "task": "classify", "labels": json.dumps(["Offensive", "Not offensive"]),
                              "annotators": [ids["ann1"], ids["ann2"]], "reviewers": [ids["reviewer1"]], "review_every": 2})
ok(r.status_code == 200, "projet de classification de textes créé"); tx = Project.objects.get(name="Tox"); ok(tx.task == "classify", "type d'annotation = classify")
tf = f("texts.csv", b"id,text\nt1,you are an idiot\nt2,thanks a lot\nt3,what a stupid take\nt4,have a nice day\nt5,shut up\nt6,great work\n")
gl = f("gold.csv", b"id,label\nt1,Offensive\nt2,Not offensive\n")
r = ac.post(f"/api/projects/{tx.id}/images/", {"images": [tf], "golden": gl}).json(); ok(r["stats"]["added"] == 6 and r["stats"]["golden"] == 2, "textes importés + golden de classification " + str(r["stats"]))
ok(Image.objects.get(project=tx, original_name="t1").golden_boxes == [{"label": "Offensive"}], "golden = un label")
ac.post(f"/api/projects/{tx.id}/distribute/")
ca = cl("ann1"); n1 = ca.get(f"/api/projects/{tx.id}/next/").json(); it = n1["item"]
ok(it["task"] == "classify" and it["kind"] == "text" and "Offensive" in it["labels"], "l'annotateur reçoit un item de classification")
ok(J(ca, f"/api/assignments/{it['id']}/submit/", {"boxes": []}).status_code == 400, "classification : un label est obligatoire")
ok(J(ca, f"/api/assignments/{it['id']}/submit/", {"boxes": [{"label": "Inconnu"}]}).status_code == 400, "classification : label inconnu refusé")
ok(J(ca, f"/api/assignments/{it['id']}/submit/", {"boxes": [{"label": "Offensive"}, {"label": "Not offensive"}]}).status_code == 400, "classification : un seul label")
# flèches : aller / retour sans rien soumettre
nx = ca.get(f"/api/projects/{tx.id}/next/?nav=next&cur={it['id']}").json(); ok(nx["item"]["id"] != it["id"] and nx["open"] >= 2, "flèche suivant : autre data, rien soumis")
pv = ca.get(f"/api/projects/{tx.id}/next/?nav=prev&cur={nx['item']['id']}").json(); ok(pv["item"]["id"] == it["id"], "flèche précédent : retour à la première")
ok(Assignment.objects.get(pk=it["id"]).annotated_at is None, "naviguer ne soumet rien")
# skip : l'admin et le reviewer sont prévenus
before_a, before_r = Notification.objects.filter(user__username="admin").count(), Notification.objects.filter(user__username="reviewer1").count()
ok(J(ca, f"/api/assignments/{it['id']}/skip/", {}).status_code == 200, "skip accepté")
ok(Notification.objects.filter(user__username="admin").count() == before_a + 1 and Notification.objects.filter(user__username="reviewer1").count() == before_r + 1, "admin ET reviewer notifiés du skip")
csvr = ac.get("/api/skipped/file/"); ok(csvr.status_code == 200 and b"TXT-" in csvr.content and b"Tox" in csvr.content, "fichier CSV des skips (admin)")
rc1 = cl("reviewer1"); csvr1 = rc1.get("/api/skipped/file/"); ok(csvr1.status_code == 200 and b"TXT-" in csvr1.content, "fichier CSV des skips (reviewer)")
ok(cl("reviewer2").get("/api/skipped/file/").content.count(b"\n") <= 1 or b"TXT-" not in cl("reviewer2").get("/api/skipped/file/").content, "un autre reviewer ne voit pas ces skips")
ok(ca.get("/api/skipped/file/").status_code == 403, "fichier réservé à l'admin et aux reviewers")
st = rc1.get("/api/state/").json(); sk = [x for L in st.get("skipped_open", {}).values() for x in L]; ok(any(x["aid"] == it["id"] for x in sk), "le reviewer voit la data passée")
ok(J(cl("reviewer2"), f"/api/assignments/{it['id']}/take/", {}).status_code == 404, "un autre reviewer ne peut pas la prendre")
ok(J(rc1, f"/api/assignments/{it['id']}/take/", {}).status_code == 200, "le reviewer la prend")
ok(Assignment.objects.get(pk=it["id"]).fix_by.username == "reviewer1", "elle apparaît dans ses « Data to fix »")
ok(J(rc1, f"/api/assignments/{it['id']}/fix/", {"boxes": [{"label": "Offensive"}]}).status_code == 200, "le reviewer l'annote lui-même (validée)")
# soumission normale, score golden et export
g1 = Assignment.objects.filter(annotator__username="ann1", image__original_name="t1").first(); g2 = None
for a in Assignment.objects.filter(annotator__username="ann1", image__project=tx, annotated_at__isnull=True):
    lab = "Offensive" if a.image.original_name in ("t1", "t3", "t5") else "Not offensive"
    J(ca, f"/api/assignments/{a.id}/submit/", {"boxes": [{"label": lab}]})
from core import services as sv
sc = sv.annotator_scores(tx, User.objects.get(username="ann1")); ok(sc["gold_total"] >= 0 and sc["done"] >= 1, "scores calculés pour la classification")
ok(sv.matches([{"label": "A"}], [{"label": "A"}], "text", "classify") and not sv.matches([{"label": "A"}], [{"label": "B"}], "text", "classify"), "comparaison au golden : même label")
for fm in ("csv", "json", "jsonl"):
    e = ac.get(f"/api/projects/{tx.id}/export/?fmt={fm}&golden=1&unreviewed=1&min_quality=0"); ok(e.status_code == 200, "export classification " + fm)
ok(b"label" in ac.get(f"/api/projects/{tx.id}/export/?fmt=csv&golden=1").content, "export CSV : colonne label")
r = ac.post("/api/projects/", {"name": "Safe", "data_type": "image", "task": "classify", "labels": json.dumps(["Safe", "Unsafe"]), "annotators": [ids["ann3"]], "reviewers": [ids["reviewer2"]]}); ok(r.status_code == 200, "projet de classification d'images créé")
sf = Project.objects.get(name="Safe"); ac.post(f"/api/projects/{sf.id}/images/", {"images": [f("s1.jpg", img((0, 90, 0)))], "golden": f("g.csv", b"filename,label\ns1.jpg,Safe\n")})
ok(Image.objects.get(project=sf).golden_boxes == [{"label": "Safe"}], "image : golden de classification")
ok(ac.get(f"/api/projects/{sf.id}/export/?fmt=coco").status_code == 200, "format inconnu → format par défaut (csv)")

print("== Sécurité et exploitation")
cache.clear(); bad = Client(HTTP_HOST=HOST); codes = [J(bad, "/api/login/", {"username": "ghost", "password": "x"}).status_code for _ in range(6)]
ok(codes == [400] * 5 + [429], "blocage après 5 échecs de connexion : " + str(codes))
ok(J(bad, "/api/login/", {"username": "ghost", "password": "x"}).status_code == 429, "…même avec un bon mot de passe pendant le blocage") ; cache.clear()
mk = lambda pw: J(ac, "/api/accounts/", {"first_name": "T", "username": "t" + pw[:3], "role": "annotator", "password": pw})
ok("numeric" in mk("12345678").json()["error"] and "common" in mk("password1").json()["error"], "mots de passe numériques ou courants refusés")
ev = ac.get("/api/activity/").json()["events"]; acts = {e["action"] for e in ev}
ok({"project_created", "images_imported", "dataset_exported", "project_deleted", "image_reopened", "login_locked"} <= acts, "journal d'activité : " + ", ".join(sorted(acts)))
ok(cl("ann1").get("/api/activity/").status_code == 403, "journal réservé à l'admin")
ok(Client(HTTP_HOST=HOST).get("/healthz").json() == {"status": "ok"}, "/healthz")
out = tempfile.mkdtemp(); call_command("backup", "--no-media", "--out", out); zf = zipfile.ZipFile(os.path.join(out, os.listdir(out)[0]))
ok("dump.json" in zf.namelist() and b"core.project" in zf.read("dump.json"), "commande backup : archive avec dump de la base")
print("\nTous les tests API passent.")
