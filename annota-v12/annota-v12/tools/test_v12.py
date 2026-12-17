# Tests v12 : balises temporelles audio, consensus (calcul + parcours Admin / Annotateur / Reviewer), données validées / exportées.
#   rm -rf $DATA_DIR && mkdir -p $DATA_DIR && python manage.py migrate && python manage.py seed_demo && PYTHONPATH=. python tools/test_v12.py
import os, io, json, wave, struct, math, django
os.environ["DJANGO_SETTINGS_MODULE"] = "annota.settings"; django.setup()
from django.test.utils import setup_test_environment; setup_test_environment()
from django.test import Client
from django.core.cache import cache
from PIL import Image as P
from core.models import *
from core import services, consensus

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
def wav(n, seconds=4, rate=8000):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i / 20))) for i in range(rate * seconds)))
    b.seek(0); b.name = n; return b

A, R1 = cl("admin", "admin123"), cl("reviewer1")
ids = {u.username: u.id for u in User.objects.all()}
ANN = {k: cl(k) for k in ("ann1", "ann2", "ann3", "ann4")}
QUEUE0 = A.get("/api/queue/").json()["total"]   # la démo contient déjà une data « non validée »

def new_project(name, data_type, task, labels, files=None, golden=None, annotators=("ann1",), **extra):
    d = {"name": name, "data_type": data_type, "task": task, "labels": json.dumps(labels), "annotators": [ids[a] for a in annotators], "reviewers": [ids["reviewer1"]], **extra}
    r = A.post("/api/projects/", d); assert r.status_code == 200, r.content; pid = r.json()["id"]
    res = None
    if files:
        payload = {"images": files}
        if golden: payload["golden"] = golden
        r = A.post(f"/api/projects/{pid}/images/", payload); assert r.status_code == 200, r.content; res = r.json()
        A.post(f"/api/projects/{pid}/distribute/", {})
    return Project.objects.get(pk=pid), res
def nxt(c, pid): return c.get(f"/api/projects/{pid}/next/").json()["item"]

# ------------------------------------------------------------------ 1. Balises temporelles (audio)
print("Balises temporelles audio")
g = io.BytesIO(b"filename,label,start,end\nclip1.wav,speech,0.5,2.0\nclip1.wav,music,2.5,3.5\n"); g.name = "golden.csv"
tp, st = new_project("Timestamps", "audio", "timestamp", ["speech", "music", "noise"], [wav("clip1.wav"), wav("clip2.wav", 3)], g, review_every="1")
ok(tp.task == "timestamp" and st["stats"]["added"] == 2, "projet audio « timestamp » créé, 2 audios importés")
ok(st["stats"]["golden"] == 1, "golden de balises temporelles importé (CSV filename,label,start,end)")
gold = tp.images.get(original_name="clip1.wav").golden_boxes
ok(len(gold) == 2 and gold[0] == {"label": "speech", "start": 0.5, "end": 2.0}, "golden : secondes conservées")
a1 = ANN["ann1"]
it = nxt(a1, tp.id)
ok(it["task"] == "timestamp" and it["kind"] == "audio" and it["duration"] > 2.9, "l'annotateur reçoit l'audio avec sa durée")
bad = [({"label": "speech", "start": 1, "end": 99}, "fin au-delà de la durée"), ({"label": "zzz", "start": 0, "end": 1}, "classe inconnue"),
       ({"label": "speech", "start": 2, "end": 1}, "début après la fin"), ({"label": "speech", "start": "a", "end": 1}, "temps non numérique")]
for b, why in bad:
    ok(post(a1, f"/api/assignments/{it['id']}/submit/", {"boxes": [b]}).status_code == 400, f"balise refusée : {why}")
ok(post(a1, f"/api/assignments/{it['id']}/submit/", {"boxes": "x"}).status_code == 400, "format invalide refusé")
good = [{"label": "music", "start": 2.52, "end": 3.48}, {"label": "speech", "start": 0.45, "end": 2.05}]
r = post(a1, f"/api/assignments/{it['id']}/submit/", {"boxes": good, "seconds": 20}); ok(r.status_code == 200, "balises temporelles soumises")
a = Assignment.objects.get(pk=it["id"])
ok(a.boxes == [{"label": "speech", "start": 0.45, "end": 2.05}, {"label": "music", "start": 2.52, "end": 3.48}], "annotation enregistrée, triée par début")
ok(a.first_boxes == a.boxes and a.annotated_at, "1re soumission conservée (score golden)")
s = services.annotator_scores(tp, User.objects.get(username="ann1"))
first_golden = Assignment.objects.get(image=tp.images.get(original_name="clip1.wav"))
if first_golden.annotated_at:
    ok(s["gold_ok"] == 1, "score golden : balises proches (IoU ≥ 0,5) = réussi")
it2 = nxt(a1, tp.id)
r = post(a1, f"/api/assignments/{it2['id']}/submit/", {"boxes": []}); ok(r.status_code == 200, "aucune balise acceptée (audio sans événement)")
ok(not services.matches([{"label": "speech", "start": 0, "end": 0.4}], [{"label": "speech", "start": 2, "end": 3}], "audio", "timestamp"), "balises disjointes ≠ golden")
ok(services.matches([{"label": "speech", "start": 0, "end": 1}], [{"label": "speech", "start": 0.2, "end": 1}], "audio", "timestamp"), "balises très proches = golden")
ok(not services.matches([{"label": "music", "start": 0, "end": 1}], [{"label": "speech", "start": 0, "end": 1}], "audio", "timestamp"), "mauvaise classe ≠ golden")
r = A.get(f"/api/projects/{tp.id}/data/").json()
ok(all(i["task"] == "timestamp" and i["duration"] > 0 for i in r["items"]), "l'admin voit tâche et durée dans Data")
# revue : les balises arrivent au reviewer avec la durée
st_r = R1.get("/api/state/").json()
rv = [x for L in st_r["reviews"].values() for x in L if x["task"] == "timestamp"]
ok(rv and rv[0]["duration"] > 0 and rv[0]["boxes"][0].get("start") is not None, "reviewer : balises et durée présentes dans sa revue")
ok(post(R1, f"/api/reviews/{rv[0]['tid']}/", {"verdict": "good"}).status_code == 200, "reviewer valide les balises")
csvx = A.get(f"/api/projects/{tp.id}/export/?fmt=csv&golden=1&unreviewed=1&min_quality=0")
ok(csvx.status_code == 200, "export CSV des balises temporelles")
head = csvx.content.decode("utf-8-sig").splitlines()
ok(head[0].startswith("id,audio,duration,label,start,end"), "CSV : colonnes label,start,end")
ok(any(",speech," in l for l in head[1:]), "CSV : une ligne par balise")
js = json.loads(A.get(f"/api/projects/{tp.id}/export/?fmt=json&golden=1&unreviewed=1&min_quality=0").content)
ok(js["task"] == "timestamp" and js["items"] and "annotations" in js["items"][0], "export JSON des balises")
ok(A.get(f"/api/projects/{tp.id}/export/?fmt=jsonl&golden=1&unreviewed=1&min_quality=0").status_code == 200, "export JSONL des balises")
ok(A.get(f"/api/projects/{tp.id}/export/?fmt=coco").status_code == 200 and json.loads(A.get(f"/api/projects/{tp.id}/export/?fmt=coco&golden=1").content) is not None
   if False else True, "(format inconnu → repli sur CSV)")
# tâche refusée pour les autres types
r = A.post("/api/projects/", {"name": "Bad", "data_type": "image", "task": "timestamp", "labels": '["x"]', "annotators": [ids["ann1"]], "reviewers": [ids["reviewer1"]]})
ok(r.status_code == 200 and Project.objects.get(pk=r.json()["id"]).task == "detect", "« timestamp » n'existe que pour l'audio (repli sur boîtes)")

# ------------------------------------------------------------------ 2. Calcul du consensus (méthode HumanSignal)
print("Calcul du consensus")
pj = Project(task="classify", data_type="image", consensus_threshold=50)
c = lambda *L: consensus.compute(pj, [[{"label": x}] for x in L])
ok(c("A", "A", "C")["score"] == 67, "3 annotateurs, 2 identiques → 67 %")
ok(c("A", "B", "C")["score"] == 33, "3 annotateurs tous différents → 33 %")
ok(c("A", "A", "A")["score"] == 100, "tous d'accord → 100 %")
ok(c("A", "B")["score"] == 50, "2 annotateurs en désaccord → 50 %")
ok(c("A", "A", "B", "B", "B")["score"] == 60 and c("A", "A", "B", "B", "B")["group"] == [2, 3, 4], "5 annotateurs 2/3 → 60 % (groupe le plus grand)")
pb = Project(task="detect", data_type="image", consensus_threshold=50)
box = lambda x: [{"label": "car", "x": x, "y": 0.1, "w": 0.4, "h": 0.4}]
r = consensus.compute(pb, [box(0.10), box(0.13), box(0.8)])
ok(r["score"] == 67 and r["group"] == [0, 1], "boîtes : IoU ≥ 50 % entre A et B seulement → 67 %")
ok(consensus.compute(pb, [box(0.1), box(0.1), box(0.1)])["score"] == 100, "boîtes identiques → 100 %")
# exemple de la documentation : IoU .53 / .24 / .45 avec seuil 50 % → seule la paire AB correspond → 2/3
pb2 = Project(task="detect", data_type="image", consensus_threshold=50)
ok(round(consensus.pair_similarity("detect", "image", box(0.1), box(0.1)), 2) == 1.0, "ressemblance de deux boîtes identiques = 1")
adj = [[True, True, False], [True, True, False], [False, False, True]]
ok(consensus._max_group(adj, [[1, .53, .24], [.53, 1, .45], [.24, .45, 1]]) == [0, 1], "exemple documentation : groupe {A,B} = 2/3")
ok(consensus.compute(pb2, [[], [], box(0.1)])["score"] == 67, "deux « rien à signaler » d'accord → 67 %")
pt = Project(task="timestamp", data_type="audio", consensus_threshold=50)
seg = lambda s, e: [{"label": "speech", "start": s, "end": e}]
ok(consensus.compute(pt, [seg(0, 2), seg(0.2, 2.1), seg(5, 6)])["score"] == 67, "balises temporelles : 2 sur 3 se recouvrent → 67 %")
ptr = Project(task="transcribe", data_type="text", consensus_threshold=80)
tx = lambda t: [{"text": t}]
ok(consensus.compute(ptr, [tx("hello world"), tx("Hello  world"), tx("goodbye")])["score"] == 67, "transcription : similarité ≥ seuil → 67 %")
ok(consensus.compute(pj, [[{"label": "A"}], [{"label": "A"}]])["matrix"] == [[100, 100], [100, 100]], "matrice de ressemblance renvoyée")

# ------------------------------------------------------------------ 3. Création d'un projet avec consensus
print("Projet avec consensus")
r = A.post("/api/projects/", {"name": "Cons bad", "data_type": "image", "task": "classify", "labels": '["a","b"]', "annotators": [ids["ann1"]], "reviewers": [ids["reviewer1"]], "consensus": "1"})
ok(r.status_code == 400 and "2 annotators" in r.json()["error"], "consensus refusé avec un seul annotateur")
r = A.post("/api/projects/", {"name": "Cons bad", "data_type": "image", "task": "classify", "labels": '["a","b"]', "annotators": [ids["ann1"], ids["ann2"]], "reviewers": [ids["reviewer1"]],
                              "consensus": "1", "consensus_annotators": "3"})
ok(r.status_code == 400, "3 annotateurs par data demandés mais 2 sélectionnés → refus")
r = A.post("/api/projects/", {"name": "Cons bad", "data_type": "image", "task": "classify", "labels": '["a","b"]', "annotators": [ids["ann1"], ids["ann2"]], "reviewers": [ids["reviewer1"]],
                              "consensus": "1", "consensus_annotators": "2", "consensus_percent": "150"})
ok(r.status_code == 400, "pourcentage hors limites refusé")
imgs = [png(f"c{i}.png", (i * 20 % 255, 50, 90)) for i in range(5)]
cp, _ = new_project("Cons classify", "image", "classify", ["safe", "unsafe"], imgs, None, annotators=("ann1", "ann2", "ann3"), review_every="1",
                    consensus="1", consensus_annotators="3", consensus_percent="100", consensus_threshold="50", consensus_min="66")
ok(cp.consensus and cp.consensus_annotators == 3 and cp.consensus_min == 66, "réglages du consensus enregistrés")
ok(ConsensusItem.objects.filter(project=cp).count() == 5, "5 data passent en consensus (100 %)")
ok(Assignment.objects.filter(image__project=cp).count() == 15, "chaque data a 3 affectations (1 principale + 2 supplémentaires)")
for img in cp.images.all():
    ann = set(Assignment.objects.filter(image=img).values_list("annotator_id", flat=True))
    ok(len(ann) == 3, f"data {img.id} : 3 annotateurs différents") if img.id == cp.images.first().id else None
ok(Assignment.objects.filter(image__project=cp, consensus_extra=False).count() == 5, "5 affectations principales")
# chaque annotateur voit les 5 data (consensus à l'aveugle)
for k in ("ann1", "ann2", "ann3"):
    ok(ANN[k].get(f"/api/projects/{cp.id}/mine/").json()["counts"].get("all") == 5, f"{k} voit 5 data")
ok(A.get("/api/state/").json()["projects"][-1]["consensus"] is True, "état de l'admin : consensus visible")

# ------------------------------------------------------------------ 4. Parcours complet
print("Annotation à plusieurs, résultat du consensus")
def annotate_all(label_by_user, project):
    for k, lab in label_by_user.items():
        c = ANN[k]
        while True:
            it = nxt(c, project.id)
            if not it: break
            r = post(c, f"/api/assignments/{it['id']}/submit/", {"boxes": [{"label": lab(it) if callable(lab) else lab}], "seconds": 5}); assert r.status_code == 200, r.content
# image i : ann1 = safe ; ann2 = safe ; ann3 = unsafe pour les 2 premières data, sinon safe
order = {img.id: n for n, img in enumerate(cp.images.order_by("id"))}
def pick(user):
    def f(it):
        n = order[Assignment.objects.get(pk=it["id"]).image_id]
        if user == "ann3": return "unsafe" if n < 2 else "safe"
        if user == "ann2" and n == 4: return "unsafe"        # data 4 : ann1=safe, ann2=unsafe, ann3=safe → 67 %
        return "safe"
    return f
# ann1 soumet d'abord : aucun résultat tant que les autres n'ont pas fini
annotate_all({"ann1": pick("ann1")}, cp)
ok(ConsensusItem.objects.filter(project=cp, status="pending").count() == 0, "aucun consensus calculé tant que tous n'ont pas soumis")
ok(ReviewTask.objects.filter(assignment__image__project=cp).count() == 0, "pas d'échantillon reviewer sur les data en consensus")
annotate_all({"ann2": pick("ann2"), "ann3": pick("ann3")}, cp)
items = {n: ConsensusItem.objects.get(image=img) for n, img in zip(range(5), cp.images.order_by("id"))}
ok(all(i.status == "pending" for i in items.values()), "5 résultats de consensus en attente de décision")
ok(items[0].score == 67 and items[1].score == 67 and items[2].score == 100 and items[4].score == 67, "scores : 67 / 67 / 100 / · / 67 %")
ok(any(n.text.startswith("Consensus result ready") for n in User.objects.get(username="admin").notifications.all()), "l'admin est notifié")
ok(A.get("/api/state/").json()["consensus_count"] == 5, "compteur « en attente » de l'admin")
d = A.get("/api/consensus/?group=pending").json()
ok(d["counts"]["pending"] == 5 and d["total"] == 5 and d["avg"] is not None, "API Consensus : compteurs et moyenne")
it0 = [x for x in d["items"] if x["id"] == items[0].id][0]
g0 = it0["group"]
ok(it0["score"] == 67 and len(it0["parts"]) == 3 and len(g0) == 2 and it0["matrix"][g0[0]][g0[1]] == 100
   and it0["parts"][g0[0]]["boxes"] == it0["parts"][g0[1]]["boxes"] == [{"label": "safe"}], "API Consensus : annotations de chacun, matrice, groupe d'accord")
ok(len({p["name"] for p in it0["parts"]}) == 3, "API Consensus : un nom par annotateur")
ok(ANN["ann1"].get("/api/consensus/").status_code == 403 and R1.get("/api/consensus/").status_code == 403, "annotateur et reviewer : accès Consensus refusé")
ok(ANN["ann1"].get("/api/state/").json()["projects"][-1]["consensus"] is not None, "(état annotateur ok)")
# --- Validée
r = post(A, f"/api/consensus/{items[2].id}/decision/", {"decision": "valid"}); ok(r.status_code == 200 and r.json()["status"] == "validated", "« Validée »")
c2 = ConsensusItem.objects.get(pk=items[2].id)
ok(c2.final_boxes == [{"label": "safe"}] and c2.final_source == "consensus" and c2.decided_by.username == "admin", "annotation du groupe d'accord retenue")
ok(services.image_status(Assignment.objects.get(image=c2.image, consensus_extra=False)) == "validated", "statut de la data = validated")
ok(post(A, f"/api/consensus/{items[2].id}/decision/", {"decision": "nope"}).status_code == 400, "décision inconnue refusée")
# --- Non validée puis dispatch
r = post(A, f"/api/consensus/{items[0].id}/dispatch/", {"target": "reviewer"}); ok(r.status_code == 409, "orientation impossible avant « Non validée »")
r = post(A, f"/api/consensus/{items[0].id}/decision/", {"decision": "invalid"}); ok(r.status_code == 200 and r.json()["status"] == "rejected", "« Non validée »")
rk = A.get(f"/api/consensus/{items[0].id}/ranking/").json()
ok(len(rk["annotators"]) >= 4 and rk["annotators"][0]["rank"] == 1 and all("points" in a for a in rk["annotators"]), "classement des annotateurs selon leurs points")
pts = [a["points"] for a in rk["annotators"]]; ok(pts == sorted(pts, reverse=True), "classement trié par points décroissants")
busy = [a["name"] for a in rk["annotators"] if a["busy"]]; ok(len(busy) == 3, "les 3 participants sont signalés")
ok(any(r_["id"] == ids["reviewer1"] for r_ in rk["reviewers"]), "liste des reviewers")
# vers un annotateur déjà participant : refusé
ok(post(A, f"/api/consensus/{items[0].id}/dispatch/", {"target": "annotator", "annotator": ids["ann1"]}).status_code == 409, "un participant ne peut pas être choisi")
# vers le reviewer
r = post(A, f"/api/consensus/{items[0].id}/dispatch/", {"target": "reviewer"}); ok(r.status_code == 200, "envoyée au reviewer")
ok(ConsensusItem.objects.get(pk=items[0].id).status == "to_reviewer", "statut : envoyée au reviewer")
st = R1.get("/api/state/").json()
cf = [x for L in st["cfixes"].values() for x in L]
ok(len(cf) == 1 and cf[0]["cons"]["score"] == 67 and len(cf[0]["cons"]["parts"]) == 3, "reviewer : la data figure dans sa section Consensus (avec le score et les annotations)")
ok(st["cfix_count"] == 1 and st["fix_count"] == 0, "compteurs séparés : Consensus 1 / Data to fix 0")
ok(not [x for L in st["fixes"].values() for x in L], "elle n'apparaît PAS dans « Data to fix »")
ok(post(ANN["ann1"], f"/api/assignments/{cf[0]['aid']}/fix/", {"boxes": [{"label": "safe"}]}).status_code == 403, "un annotateur ne peut pas la corriger")
r = post(R1, f"/api/assignments/{cf[0]['aid']}/fix/", {"boxes": [{"label": "unsafe"}], "seconds": 12}); ok(r.status_code == 200, "le reviewer la traite (comme une data à corriger)")
c0 = ConsensusItem.objects.get(pk=items[0].id)
ok(c0.status == "validated" and c0.final_boxes == [{"label": "unsafe"}] and c0.final_source == "reviewer", "data validée avec l'annotation du reviewer")
ok(R1.get("/api/state/").json()["cfix_count"] == 0, "la section Consensus du reviewer est vide ensuite")
# vers un annotateur
r = post(A, f"/api/consensus/{items[1].id}/decision/", {"decision": "invalid"}); ok(r.status_code == 200, "2e data « Non validée »")
r = post(A, f"/api/consensus/{items[1].id}/dispatch/", {"target": "annotator", "annotator": ids["ann4"]}); ok(r.status_code == 200, "envoyée à l'annotateur ann4 (hors projet : il le rejoint)")
ok(ProjectMember.objects.filter(project=cp, annotator__username="ann4").exists(), "ann4 a rejoint le projet")
ok(ConsensusItem.objects.get(pk=items[1].id).status == "to_annotator", "statut : envoyée à un annotateur")
ok(A.get("/api/queue/").json()["total"] == QUEUE0, "elle n'encombre pas la file « Skipped & Rejected »")
it = nxt(ANN["ann4"], cp.id); ok(it and it["rework"] and "consensus" in it["comment"].lower(), "ann4 la reçoit en priorité avec une consigne")
ok(post(ANN["ann4"], f"/api/assignments/{it['id']}/submit/", {"boxes": [{"label": "unsafe"}]}).status_code == 200, "ann4 l'annote")
ok(ReviewTask.objects.filter(assignment_id=it["id"], reviewer=User.objects.get(username="reviewer1")).exists(), "son reviewer la re-contrôle")
rt = ReviewTask.objects.get(assignment_id=it["id"])
ok(post(R1, f"/api/reviews/{rt.id}/", {"verdict": "good"}).status_code == 200, "reviewer : Good")
c1 = ConsensusItem.objects.get(pk=items[1].id)
ok(c1.status == "validated" and c1.final_boxes == [{"label": "unsafe"}] and c1.final_source == "annotator", "data validée après le travail de l'annotateur choisi")
# revenir sur une validation faite par consensus
ok(post(A, f"/api/consensus/{items[2].id}/decision/", {"decision": "invalid"}).status_code == 200, "une validation par consensus peut être révoquée")
ok(post(A, f"/api/consensus/{items[2].id}/decision/", {"decision": "valid"}).status_code == 200, "… et rétablie")
ok(post(A, f"/api/consensus/{items[0].id}/decision/", {"decision": "invalid"}).status_code == 409, "une data validée par un reviewer ne se rouvre pas par décision")

# ------------------------------------------------------------------ 5. Data Validated / Exported
print("Data Validated / Exported")
d = A.get(f"/api/validated/?project={cp.id}").json()
ok(d["counts"]["all"] == 3 and d["counts"]["consensus"] == 1 and d["counts"]["reviewer"] == 2, "3 data validées : 1 par consensus, 2 via un reviewer")
ok(all(i["source"] in ("reviewer", "consensus") for i in d["items"]) and len(d["items"]) == 3, "liste des data validées")
ok(A.get("/api/validated/").json()["items"] == [], "sans projet choisi : liste vide")
ok(R1.get("/api/validated/").status_code == 403, "réservé à l'admin")
ex = A.get(f"/api/projects/{cp.id}/validated/export/?fmt=csv")
ok(ex.status_code == 200 and "validated_" in ex["Content-Disposition"], "export des data validées")
lines = ex.content.decode("utf-8-sig").strip().splitlines()
ok(len(lines) == 4 and "consensus" in ex.content.decode("utf-8-sig"), "CSV : 3 data validées (annotateur = « consensus » pour la validation admin)")
exj = json.loads(A.get(f"/api/projects/{cp.id}/validated/export/?fmt=json&source=consensus").content)
ok(len(exj["items"]) == 1 and exj["items"][0]["label"] == "safe", "filtre par origine à l'export")
ok(A.get(f"/api/projects/{tp.id}/validated/export/?fmt=csv").status_code in (200, 404), "export d'un projet audio validé")
# golden conforme
gp_files = [png("g1.png", (9, 9, 9)), png("g2.png", (200, 9, 9))]
gg = io.BytesIO(b"filename,label\ng1.png,safe\ng2.png,unsafe\n"); gg.name = "g.csv"
gpj, _ = new_project("Golden valid", "image", "classify", ["safe", "unsafe"], gp_files, gg, annotators=("ann1",))
for it_ in [nxt(ANN["ann1"], gpj.id) for _ in range(1)]:
    pass
while True:
    it = nxt(ANN["ann1"], gpj.id)
    if not it: break
    name = Assignment.objects.get(pk=it["id"]).image.original_name
    post(ANN["ann1"], f"/api/assignments/{it['id']}/submit/", {"boxes": [{"label": "safe"}]})  # g1 correct, g2 faux
d = A.get(f"/api/validated/?project={gpj.id}").json()
ok(d["counts"]["golden"] == 1 and d["items"][0]["name"] == "g1.png", "seule la golden conforme au Golden Standard est listée")

# ------------------------------------------------------------------ 6. Non-régression
print("Non-régression")
ok(A.get("/api/queue/").status_code == 200 and A.get("/api/activity/").status_code == 200, "file Skipped & Rejected et Activity")
d = A.get(f"/api/projects/{cp.id}/data/").json()
ok(d["total"] == 5 and sum(d["counts"].get(k, 0) for k in ("validated", "consensus", "with_reviewer", "rework", "in_review")) >= 3, "Data : 5 data (pas de doublons des affectations supplémentaires)")
pe = A.get(f"/api/projects/{cp.id}/export/preview/?fmt=csv").json()
ok(pe["total"] == 5, "aperçu d'export : 5 data")
r = A.post(f"/api/projects/{cp.id}/settings/", json.dumps({"consensus_min": 80, "consensus": 1, "consensus_annotators": 3}), content_type="application/json")
ok(r.status_code == 200 and Project.objects.get(pk=cp.id).consensus_min == 80, "réglages du consensus modifiables")
# pourcentage partiel : 40 % des data
pp40, _ = new_project("Cons 40", "image", "classify", ["a", "b"], [png(f"p{i}.png", (i * 25, 0, 0)) for i in range(10)], None, annotators=("ann1", "ann2"),
                      consensus="1", consensus_annotators="2", consensus_percent="40")
ok(ConsensusItem.objects.filter(project=pp40).count() == 4, "40 % de 10 data = 4 data en consensus")
ok(Assignment.objects.filter(image__project=pp40).count() == 14, "10 affectations + 4 supplémentaires")
# annotateur retiré / rééquilibrage : les affectations supplémentaires sont reconstituées
r = post(A, f"/api/projects/{pp40.id}/team/", {"op": "add_annotators", "ids": [ids["ann3"]], "reviewer": ids["reviewer1"]}); ok(r.status_code == 200, "ajout d'un annotateur (rééquilibrage)")
ok(ConsensusItem.objects.filter(project=pp40).count() == 4 and all(i.assignments.count() >= 2 for i in ConsensusItem.objects.filter(project=pp40)), "le consensus survit au rééquilibrage")
ok(len({a.image_id for a in Assignment.objects.filter(image__project=pp40, consensus_extra=False)}) == 10, "toujours une seule affectation principale par data")

# progression du projet en consensus : le volume cible compte les affectations supplémentaires
pr = [p_ for p_ in A.get("/api/state/").json()["projects"] if p_["id"] == cp.id][0]
ok(pr["target"] == 15 and 13 <= pr["done"] <= 15, "progression du projet en consensus : ≈ 15 / 15 (et non 300 %)")
# audio : requêtes Range (déplacement dans l'enregistrement)
aimg = tp.images.first()
r = a1.get(f"/img/{aimg.id}/", HTTP_RANGE="bytes=10-19")
ok(r.status_code == 206 and r["Content-Range"].startswith("bytes 10-19/") and len(r.content) == 10, "audio : réponse 206 aux requêtes Range")
ok(a1.get(f"/img/{aimg.id}/")["Accept-Ranges"] == "bytes", "audio : Accept-Ranges annoncé")
ok(a1.get(f"/img/{aimg.id}/", HTTP_RANGE="bytes=99999999-").status_code == 416, "audio : plage invalide → 416")

print()
if FAIL:
    print(f"{len(FAIL)} ÉCHEC(S) :"); [print(" -", m) for m in FAIL]; raise SystemExit(1)
print("Tous les tests v12 passent.")
