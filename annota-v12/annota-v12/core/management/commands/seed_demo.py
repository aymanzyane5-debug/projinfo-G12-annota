"""Jeu de démonstration : python manage.py seed_demo
Détection de véhicules (boîtes) · mots offensifs (textes) · classification offensif / non offensif ·
v8 : bâtiments (polygones, avec 14 jours d'historique) · tags d'avis clients (multi-labels, annotation seule)."""
import math
import random
from datetime import datetime, time, timedelta
from io import BytesIO

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from PIL import Image as PILImage, ImageDraw

from core import services
from django.utils import timezone

from core.models import Assignment, Image, Project, ProjectMember, ReviewTask, User, WorkLog
from core.views import _resolve_text_golden

SHAPES = {"voiture": (96, 46, (52, 120, 200)), "camion": (160, 66, (214, 128, 40)), "moto": (50, 36, (70, 70, 80))}


def make_image(seed):
    rnd, (W, H) = random.Random(seed), (480, 320)
    img = PILImage.new("RGB", (W, H), (120, 150, 190))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 150, W, H], fill=(70, 72, 78))
    boxes = []
    for _ in range(rnd.randint(1, 3)):
        label = rnd.choice(list(SHAPES))
        w, h, color = SHAPES[label]
        for _try in range(30):
            x, y = rnd.randint(10, W - w - 10), rnd.randint(140, H - h - 10)
            if all(x + w < b[0] or x > b[0] + b[2] or y + h < b[1] or y > b[1] + b[3] for b in [(bx["x"] * W, bx["y"] * H, bx["w"] * W, bx["h"] * H) for bx in boxes]):
                d.rectangle([x, y, x + w, y + h], fill=color)
                d.ellipse([x + 6, y + h - 8, x + 22, y + h + 8], fill=(20, 20, 20))
                d.ellipse([x + w - 22, y + h - 8, x + w - 6, y + h + 8], fill=(20, 20, 20))
                boxes.append({"label": label, "x": x / W, "y": y / H, "w": w / W, "h": (h + 8) / H})
                break
    buf = BytesIO()
    img.save(buf, "JPEG")
    return buf.getvalue(), boxes


CLEAN = ["The delivery was fast and the packaging was perfect.", "I really enjoyed the new update, great work!",
         "Customer support answered within five minutes.", "Not sure about the price, but the quality is fine.",
         "Le produit est conforme à la description, merci.", "Très bon service, je recommande.",
         "The app crashes sometimes but overall it works well.", "Thanks for the quick refund."]
OFFENSIVE = ["You are an idiot if you believe this seller.", "This update is trash and the developers are stupid.",
             "What a loser, he never answers messages.", "Shut up and read the instructions, moron.",
             "Quelle bande de crétins, ce service est nul.", "Only a dumb person would buy this garbage.",
             "He is a total idiot and a loser, avoid him.", "Your support is useless, you stupid people."]
BAD_WORDS = ["idiot", "stupid", "loser", "moron", "dumb", "trash", "garbage", "crétins", "nul"]


def make_texts(n=40):
    """Textes de démonstration (un peu plus de la moitié contient des mots offensifs)."""
    rnd, out = random.Random(7), []
    while len(out) < n:
        text = " ".join(rnd.sample(OFFENSIVE if len(out) % 2 else CLEAN, 1) + rnd.sample(CLEAN + OFFENSIVE, 1))
        if text not in out:
            out.append(text)
    return out


def user(username, first, last, role, password, **extra):
    u, _ = User.objects.get_or_create(username=username)
    u.first_name, u.last_name, u.role, u.email = first, last, role, f"{username}@annota.io"
    for k, v in extra.items():
        setattr(u, k, v)
    u.set_password(password)
    u.save()
    return u


class Command(BaseCommand):
    def handle(self, *args, **opts):
        admin = user("admin", "Admin", "Chairi", "admin", "admin123", is_staff=True, is_superuser=True)
        revs = [user("reviewer1", "Sarah", "Berrada", "reviewer", "demo1234"), user("reviewer2", "Karim", "Idrissi", "reviewer", "demo1234")]
        anns = [user(n, f, l, "annotator", "demo1234")
                for n, f, l in [("ann1", "Ahmed", "Hamdi"), ("ann2", "Youssef", "El Mansouri"), ("ann3", "Kenza", "Tazi"), ("ann4", "Omar", "Benali")]]
        p = Project.objects.create(name="Vehicle Detection (demo)", client="CityMobility", labels="voiture\ncamion\nmoto", instructions="Draw a tight box around every vehicle visible in the image.\n- One box per vehicle.\n- Partially visible vehicles count if more than half is visible.\n- If there is no vehicle, submit with no box.",
                                   review_every=6, created_by=admin)
        p.reviewers.set(revs)
        for i, a in enumerate(anns):  # ann1, ann2 -> reviewer1 ; ann3, ann4 -> reviewer2
            ProjectMember.objects.create(project=p, annotator=a, reviewer=revs[i // 2])
        for i in range(36):
            data, boxes = make_image(i)
            img = Image(project=p, original_name=f"road_{i:03d}.jpg", is_golden=i % 4 == 0, golden_boxes=boxes if i % 4 == 0 else [])
            services.attach_file(img, img.original_name, ContentFile(data))
            img.save()
        services.distribute(p)
        t = Project.objects.create(name="Offensive Words (demo)", client="SafeChat", data_type=Project.TEXT, labels="Offensive",
                                   instructions="Select every offensive word or insult in the text and tag it.\n- Highlight the word only, not the whole sentence.\n- If the text has no offensive word, submit without any highlight.",
                                   review_every=6, created_by=admin)
        t.reviewers.set(revs)
        for i, a in enumerate(anns):
            ProjectMember.objects.create(project=t, annotator=a, reviewer=revs[i // 2])
        for i, text in enumerate(make_texts()):
            gold = i % 4 == 0
            Image.objects.create(project=t, original_name=f"comment_{i:03d}", text=text, is_golden=gold, sha1=f"demo-text-{i}",
                                 golden_boxes=_resolve_text_golden(text, [{"label": "Offensive", "word": w} for w in BAD_WORDS], ["Offensive"]) if gold else [])
        services.distribute(t)
        c = Project.objects.create(name="Offensive or Not (classification demo)", client="SafeChat", data_type=Project.TEXT, task=Project.CLASSIFY,
                                   labels="Offensive\nNot offensive",
                                   instructions="Read the whole text and choose ONE label.\n- Offensive: insult, threat or hate.\n- Not offensive: everything else.\n- Too hard? Use the arrows to come back later, or Skip: your reviewer and the admin will be told.",
                                   review_every=6, created_by=admin)
        c.reviewers.set(revs)
        for i, a in enumerate(anns):
            ProjectMember.objects.create(project=c, annotator=a, reviewer=revs[i // 2])
        for i, text in enumerate(make_texts(24)):
            bad = any(w in text.lower() for w in BAD_WORDS)
            Image.objects.create(project=c, original_name=f"post_{i:03d}", text=text, is_golden=i % 4 == 0, sha1=f"demo-cls-{i}",
                                 golden_boxes=[{"label": "Offensive" if bad else "Not offensive"}] if i % 4 == 0 else [])
        services.distribute(c)
        v8_demo(admin, revs, anns)
        self.stdout.write(self.style.SUCCESS("Démo prête (boîtes, textes, classification, polygones, tags + 14 jours d'historique). admin/admin123 · reviewer1, reviewer2, ann1..ann4 / demo1234"))


# ---------- v8 : polygones, tags et historique de 14 jours pour la page Performance ----------
def make_poly_image(seed):
    rnd, (W, H) = random.Random(1000 + seed), (480, 320)
    img = PILImage.new("RGB", (W, H), (96, 130, 92))
    d = ImageDraw.Draw(img)
    polys = []
    for k in range(rnd.randint(1, 3)):
        cx, cy, r, n = 80 + k * 150 + rnd.randint(-20, 20), rnd.randint(90, 230), rnd.randint(38, 60), rnd.choice([3, 4, 5, 6])
        a0 = rnd.random() * math.pi
        pts = [(cx + r * math.cos(a0 + 2 * math.pi * j / n), cy + r * math.sin(a0 + 2 * math.pi * j / n)) for j in range(n)]
        label = "building" if n >= 4 else "shed"
        d.polygon(pts, fill=(200, 196, 186) if label == "building" else (150, 98, 70), outline=(40, 40, 40))
        polys.append({"label": label, "points": [[round(x / W, 4), round(y / H, 4)] for x, y in pts]})
    buf = BytesIO()
    img.save(buf, "JPEG")
    return buf.getvalue(), polys


TOPICS = {"Price": ["too expensive", "great value for money", "the price went up again"], "Delivery": ["arrived two days late", "fast delivery", "the parcel was damaged"],
          "Quality": ["solid build quality", "it broke after a week", "the material feels cheap"], "Support": ["support never answered", "the agent was very helpful", "I had to call three times"]}


def make_tag_texts(n=40):
    rnd, out = random.Random(11), []
    while len(out) < n:
        tags = sorted(rnd.sample(list(TOPICS), rnd.choice([0, 1, 1, 2, 2, 3])))
        parts = [rnd.choice(TOPICS[t]) for t in tags] or [rnd.choice(["I use it every day", "Nothing special to say", "My second order here"])]
        text = (", ".join(parts) + ".").capitalize()
        if text not in [t for t, _ in out]:
            out.append((text, tags))
    return out


def _at(day, rnd):
    return timezone.make_aware(datetime.combine(day, time(rnd.randint(8, 17), rnd.randint(0, 59), rnd.randint(0, 59))))


def simulate(project, truth, skill, rnd, days=13, share=0.72):
    """Simule le travail passé : chaque annotateur soumet ~72 % de ses data sur les `days` derniers jours, avec un taux d'erreur
    propre (skill), les reviewers rendent leurs verdicts, et le temps actif est enregistré jour par jour."""
    today, secs = timezone.localdate(), {}
    for m in project.members.select_related("annotator", "reviewer"):
        u = m.annotator
        mine = list(Assignment.objects.filter(image__project=project, annotator=u).select_related("image").order_by("id"))
        todo = mine[:int(len(mine) * share)]
        stop = 4 if u.username == "ann4" else 0  # ann4 n'a plus travaillé depuis 4 jours : alerte « inactif »
        work_days = [today - timedelta(days=k) for k in range(days, stop - 1 if stop else -1, -1) if (today - timedelta(days=k)).weekday() != 6]
        for n, a in enumerate(todo):
            day = work_days[min(int(n * len(work_days) / max(len(todo), 1)), len(work_days) - 1)]
            ann = truth(a.image)
            if rnd.random() > skill[u.username]:
                ann = degrade(project, ann, rnd)
            sec = rnd.randint(25, 95) if project.task != Project.MULTILABEL else rnd.randint(8, 30)
            services.submit_annotation(a, ann, sec)
            when = _at(day, rnd)
            Assignment.objects.filter(pk=a.pk).update(annotated_at=when)
            secs[(u.id, day)] = secs.get((u.id, day), 0) + sec
            for t in ReviewTask.objects.filter(assignment=a, verdict=ReviewTask.PENDING):
                if n >= len(todo) - 2:
                    continue  # les 2 dernières restent en attente de contrôle
                good = services.matches(ann, truth(a.image), project.data_type, project.task)
                services.review_decision(t, ReviewTask.VALID if good else ReviewTask.INVALID,
                                         "" if good else "Some objects are missing or badly outlined — please check every object.")
                ReviewTask.objects.filter(pk=t.pk).update(decided_at=when + timedelta(hours=rnd.randint(1, 20)))
    for (uid, day), sec in secs.items():  # temps actif dans l'éditeur ≈ temps sur les data + pauses courtes
        WorkLog.objects.update_or_create(user_id=uid, project=project, date=day, source=WorkLog.APP, defaults={"seconds": int(sec * rnd.uniform(1.1, 1.35))})


def degrade(project, ann, rnd):
    ann = [dict(b) for b in ann]
    if project.task == Project.MULTILABEL:
        labels = project.label_list
        extra = rnd.choice(labels)
        return [b for b in ann if b["label"] != extra] if any(b["label"] == extra for b in ann) else ann + [{"label": extra}]
    if ann and rnd.random() < .6:
        ann.pop(rnd.randrange(len(ann)))
    elif ann:
        b = ann[0]
        b["points"] = [[min(max(x + .08, 0), 1), y] for x, y in b["points"]]
    return ann


def v8_demo(admin, revs, anns):
    rnd, today = random.Random(42), timezone.localdate()
    skill = {"ann1": .95, "ann2": .86, "ann3": .9, "ann4": .68}
    team = lambda p: ([ProjectMember.objects.create(project=p, annotator=a, reviewer=revs[i // 2]) for i, a in enumerate(anns)], p.reviewers.set(revs))
    # 1) Polygones (segmentation) avec revue
    bp = Project.objects.create(name="Building Footprints (polygon demo)", client="GeoMaps", task=Project.POLYGON, labels="building\nshed", review_every=3,
                                daily_target=2, daily_hours=1, start_date=today - timedelta(days=14), end_date=today + timedelta(days=6), created_by=admin,
                                instructions="Outline every roof with a polygon, following its edges.\n- building: 4 corners or more.\n- shed: small triangular roofs.\n- Click the first point (or press Enter) to close a polygon.")
    team(bp)
    truth = {}
    for i in range(96):
        data, polys = make_poly_image(i)
        img = Image(project=bp, original_name=f"tile_{i:03d}.jpg", is_golden=i % 4 == 0, golden_boxes=polys if i % 4 == 0 else [])
        services.attach_file(img, img.original_name, ContentFile(data))
        img.save()
        truth[img.id] = polys
    services.distribute(bp)
    simulate(bp, lambda im: truth[im.id], skill, rnd)
    # 2) Tags (multi-labels) sur des textes, annotation seule (sans échantillon pour le reviewer)
    tg = Project.objects.create(name="Product Review Tags (tags demo)", client="ShopVoice", data_type=Project.TEXT, task=Project.MULTILABEL,
                                labels="Price\nDelivery\nQuality\nSupport", review_every=0, daily_target=1, daily_hours=0.5,
                                start_date=today - timedelta(days=14), end_date=today + timedelta(days=20), created_by=admin,
                                instructions="Tick every topic the customer talks about (none, one or several).\n- Price: price, value for money.\n- Delivery: shipping, parcel.\n- Quality: product quality, defects.\n- Support: customer service.")
    team(tg)
    tags = {}
    for i, (text, t) in enumerate(make_tag_texts(64)):
        img = Image.objects.create(project=tg, original_name=f"review_{i:03d}", text=text, sha1=f"demo-tag-{i}", is_golden=i % 4 == 0,
                                   golden_boxes=[{"label": x} for x in t] if i % 4 == 0 else [])
        tags[img.id] = [{"label": x} for x in t]
    services.distribute(tg)
    simulate(tg, lambda im: tags[im.id], skill, rnd)
