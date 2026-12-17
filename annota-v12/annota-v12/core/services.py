"""Logique métier : répartition, envoi au reviewer, boucle de correction, comparaison au golden, scores, points."""
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import Assignment, AuditLog, ConsensusItem, Notification, Project, ProjectMember, ReviewTask, User

IOU_THRESHOLD = 0.5                                   # recouvrement minimal boîte annotée / boîte golden
POINTS = {"annotation": 1, "golden": 5, "review": 5}  # barème des points d'un annotateur


def pct(num, den):
    return round(100 * num / den) if den else 0


def notify(users, text):
    Notification.objects.bulk_create([Notification(user=u, text=text[:300]) for u in users])


def audit(user, action, detail=""):
    AuditLog.objects.create(user=user if getattr(user, "pk", None) else None, action=action, detail=str(detail)[:300])


def managers():
    return User.objects.filter(Q(role=User.ADMIN) | Q(is_superuser=True), is_active=True).distinct()


# ---------- Textes : positions en unités UTF-16 (celles de JavaScript) ----------
def u16len(text):
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def u16slice(text, start, end):
    return text.encode("utf-16-le", "surrogatepass")[2 * start: 2 * end].decode("utf-16-le", "replace")


def item_code(image):
    """Identifiant affiché d'une data : OBJ-12 (image) ou TXT-12 (texte)."""
    prefix = {Project.TEXT: "TXT", Project.AUDIO: "AUD"}.get(image.project.data_type, "OBJ")
    return f"{prefix}-{image.id}"


# ---------- Comparaison au golden ----------
def iou(a, b):
    iw = max(0, min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"]))
    ih = max(0, min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"]))
    inter = iw * ih
    union = a["w"] * a["h"] + b["w"] * b["h"] - inter
    return inter / union if union else 0


def span_iou(a, b):
    """Recouvrement de deux mots repérés (même principe que l'IoU des boîtes, en caractères)."""
    inter = max(0, min(a["end"], b["end"]) - max(a["start"], b["start"]))
    union = (a["end"] - a["start"]) + (b["end"] - b["start"]) - inter
    return inter / union if union else 0


def _same_objects(items, golden, overlap):
    if len(items) != len(golden):
        return False
    free = list(golden)
    for b in items:
        best = max((g for g in free if g["label"] == b["label"]), key=lambda g: overlap(b, g), default=None)
        if best is None or overlap(b, best) < IOU_THRESHOLD:
            return False
        free.remove(best)
    return True


def matches_golden(boxes, golden):
    """Image « bien annotée » = mêmes objets que le golden (même classe, IoU ≥ seuil), sans boîte en trop ni oubliée."""
    return _same_objects(boxes, golden, iou)


def matches_golden_spans(spans, golden):
    """Texte « bien annoté » = exactement les mêmes mots repérés que le golden (même classe, recouvrement ≥ seuil)."""
    return _same_objects(spans, golden, span_iou)


def matches_golden_label(annotation, golden):
    """Classification : « bien annoté » = le même label que le golden."""
    return sorted(b.get("label") for b in (annotation or [])) == sorted(b.get("label") for b in (golden or []))


def _in_poly(x, y, pts):
    inside, j = False, len(pts) - 1
    for i in range(len(pts)):
        xi, yi, xj, yj = pts[i][0], pts[i][1], pts[j][0], pts[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi:
            inside = not inside
        j = i
    return inside


def poly_iou(a, b, grid=96):
    """IoU de deux polygones (coordonnées normalisées), calculé par échantillonnage sur une grille couvrant leurs deux boîtes."""
    pa, pb = a["points"], b["points"]
    xs, ys = [p[0] for p in pa + pb], [p[1] for p in pa + pb]
    x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    if x1 <= x0 or y1 <= y0:
        return 0
    inter = union = 0
    for i in range(grid):
        y = y0 + (i + .5) * (y1 - y0) / grid
        for k in range(grid):
            x = x0 + (k + .5) * (x1 - x0) / grid
            ia, ib = _in_poly(x, y, pa), _in_poly(x, y, pb)
            inter += ia and ib
            union += ia or ib
    return inter / union if union else 0


KP_DIST = 0.03  # distance max. (en fraction de la largeur/hauteur) entre un point annoté et le point golden


def kp_close(a, b):
    """Recouvrement « 0 ou 1 » de deux points clés : 1 s'ils sont assez proches."""
    return 1.0 if ((a["x"] - b["x"]) ** 2 + (a["y"] - b["y"]) ** 2) ** .5 <= KP_DIST else 0.0


def norm_text(t):
    import re as _re
    return _re.sub(r"\s+", " ", str(t or "")).strip().lower()


TRANSCRIBE_MIN = 0.9  # similarité minimale d'une transcription avec le golden


def text_similarity(a, b):
    from difflib import SequenceMatcher
    a, b = norm_text(a), norm_text(b)
    if not a and not b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def seg_iou(a, b):
    """Recouvrement de deux intervalles de temps (balises temporelles audio)."""
    inter = max(0.0, min(a["end"], b["end"]) - max(a["start"], b["start"]))
    union = (a["end"] - a["start"]) + (b["end"] - b["start"]) - inter
    return inter / union if union > 0 else 0.0


def matches(annotation, golden, data_type, task="detect"):
    if task == Project.TIMESTAMP:
        return _same_objects(annotation or [], golden or [], seg_iou)
    if task in (Project.CLASSIFY, Project.MULTILABEL):
        return matches_golden_label(annotation, golden)
    if task == Project.POLYGON:
        return _same_objects(annotation or [], golden or [], poly_iou)
    if task == Project.KEYPOINT:
        return _same_objects(annotation or [], golden or [], kp_close)
    if task == Project.TRANSCRIBE:
        a, g = (annotation or [{}])[0].get("text", "") if annotation else "", (golden or [{}])[0].get("text", "") if golden else ""
        return text_similarity(a, g) >= TRANSCRIBE_MIN
    return (matches_golden_spans if data_type == Project.TEXT else matches_golden)(annotation or [], golden or [])


# ---------- Répartition ----------
def pick_reviewer(project):
    """Reviewer du projet qui supervise le moins d'annotateurs (affectation équilibrée)."""
    revs = list(project.reviewers.order_by("id"))
    load = {r.id: project.members.filter(reviewer=r).count() for r in revs}
    return min(revs, key=lambda r: (load[r.id], r.id))


@transaction.atomic
def distribute(project, rebalance=False):
    """Répartit les images non assignées équitablement (écart max. d'une image) ; les golden sont
    répartis à part pour que chaque annotateur en reçoive autant (±1)."""
    if rebalance:  # ré-équilibrage : on redistribue ce qui n'est pas encore annoté
        # (les data passées ou renvoyées à un reviewer attendent une décision de l'admin : on n'y touche pas)
        Assignment.objects.filter(image__project=project, annotated_at__isnull=True, rework=False, skipped=False, fix_by__isnull=True).delete()
    annotators = list(project.annotators.order_by("id"))
    if not annotators:
        return 0
    mine = {a.id: Assignment.objects.filter(annotator=a, image__project=project) for a in annotators}
    total = {i: q.count() for i, q in mine.items()}
    gold = {i: q.filter(image__is_golden=True).count() for i, q in mine.items()}
    pending = list(project.images.filter(assignment__isnull=True).order_by("id"))
    for image in [i for i in pending if i.is_golden] + [i for i in pending if not i.is_golden]:
        key = (lambda a: (gold[a.id], total[a.id], a.id)) if image.is_golden else (lambda a: (total[a.id], a.id))
        target = min(annotators, key=key)
        Assignment.objects.create(image=image, annotator=target)
        total[target.id] += 1
        gold[target.id] += image.is_golden
    from . import consensus
    consensus.ensure_items(project)  # data en consensus : annotateurs supplémentaires
    return len(pending)


# ---------- Annotation, contrôle et correction ----------
def _member(project, user):
    return ProjectMember.objects.filter(project=project, annotator=user).select_related("reviewer").first()


@transaction.atomic
def submit_annotation(assignment, boxes, seconds=0):
    """1re soumission : toutes les N images, la dernière annotée part chez le reviewer.
    Soumission d'une correction (rework) : l'image repart toujours chez le reviewer pour un re-contrôle."""
    project, user = assignment.image.project, assignment.annotator
    mine = Assignment.objects.filter(annotator=user, image__project=project, fix_by__isnull=True)
    member = _member(project, user)
    code = item_code(assignment.image)
    if assignment.annotated_at and assignment.rework:  # correction après un « Not good »
        assignment.boxes, assignment.rework, assignment.skipped = boxes, False, False
        assignment.seconds += seconds
        assignment.attempts += 1
        assignment.save()
        if member:
            ReviewTask.objects.create(assignment=assignment, reviewer=member.reviewer, attempt=assignment.attempts)
            notify([member.reviewer], f"Corrected item {code} is waiting for re-check in {project.name} "
                                      f"(annotator {user.display_name}).")
        _consensus_hook(assignment)
        return
    # rang d'annotation : compté sur les data dont CET annotateur a fait la 1re soumission (une data réaffectée ne fausse pas l'échantillonnage)
    rank = Assignment.objects.filter(first_annotator=user, image__project=project).count() + 1
    assignment.boxes, assignment.first_boxes, assignment.seconds = boxes, boxes, seconds
    assignment.annotated_at, assignment.first_annotator, assignment.skipped = timezone.now(), user, False
    assignment.seq = rank
    assignment.save()
    if member and project.review_every and assignment.seq % project.review_every == 0 and not assignment.consensus_id:  # le consensus tient lieu de contrôle
        ReviewTask.objects.create(assignment=assignment, reviewer=member.reviewer, attempt=1)
        notify([member.reviewer], f"New item waiting for review in {project.name} (annotator {user.display_name}).")
    _consensus_hook(assignment)
    if not mine.filter(Q(annotated_at__isnull=True, skipped=False) | Q(rework=True)).exists():
        left = mine.filter(annotated_at__isnull=True, skipped=True).count()
        notify(managers(), f"{user.display_name} finished all assigned items in {project.name}." + (f" {left} skipped item(s) still need a decision." if left else ""))


def _consensus_hook(assignment):
    if assignment.consensus_id:
        from . import consensus
        consensus.after_submission(assignment)


@transaction.atomic
def skip_assignment(assignment):
    """L'annotateur passe une data : elle part dans la file « Skipped & Rejected » de l'admin (il peut encore l'annoter via Browse tant que l'admin n'a pas décidé)."""
    assignment.skipped, assignment.skipped_at = True, timezone.now()
    assignment.skip_count += 1
    assignment.save(update_fields=["skipped", "skipped_at", "skip_count"])
    # l'admin ET le reviewer de l'annotateur sont prévenus en même temps : la data est difficile
    project, user = assignment.image.project, assignment.annotator
    member = _member(project, user)
    text = (f"{user.display_name} skipped item {item_code(assignment.image)} in {project.name} (difficult item). "
            f"Download the list of skipped items to follow up.")
    notify(list(managers()), text)
    if member:
        notify([member.reviewer], text + " You can take it and annotate it yourself (Data to fix).")


@transaction.atomic
def reviewer_take(a, reviewer):
    """Le reviewer prend lui-même une data passée par un de ses annotateurs."""
    send_to_reviewer(a, reviewer)
    notify(list(managers()), f"{reviewer.display_name} took skipped item {item_code(a.image)} in {a.image.project.name} to annotate it.")


@transaction.atomic
def review_decision(task, verdict, comment):
    """Verdict du reviewer. « Not good » renvoie l'image à l'annotateur pour correction."""
    a = task.assignment
    task.verdict, task.comment, task.decided_at = verdict, comment, timezone.now()
    task.save()
    if verdict == ReviewTask.INVALID:
        a.rework, a.rework_comment = True, comment
        a.save(update_fields=["rework", "rework_comment"])
        notify([a.annotator], f"Your annotation {item_code(a.image)} was marked Not good: {comment} — please correct it.")
    elif a.rework:
        a.rework = False
        a.save(update_fields=["rework"])
    if verdict == ReviewTask.VALID and a.consensus_id:
        from . import consensus
        consensus.resolved_by(a, "annotator")
    if task.attempt == 1:
        from .tracking import quality_watch
        quality_watch(a)


@transaction.atomic
def reopen(assignment, comment):
    """L'admin renvoie une image déjà annotée à son annotateur pour correction."""
    assignment.rework, assignment.rework_comment = True, comment
    assignment.save(update_fields=["rework", "rework_comment"])
    notify([assignment.annotator], f"Your annotation {item_code(assignment.image)} was sent back for correction: {comment}")


# ---------- Statut d'une image ----------
def image_status(a):
    """todo · skipped · with_reviewer · rework · in_review · validated · unreviewed (annotée, pas échantillonnée pour le contrôle)."""
    if a is None:
        return "unassigned"
    if a.fix_by_id and not a.fixed_at:
        return "with_reviewer"  # l'admin l'a renvoyée au reviewer, qui doit l'annoter / la corriger
    c = a.consensus if a.consensus_id else None
    if c and c.status == ConsensusItem.VALIDATED:
        return "validated"      # validée par consensus (ou corrigée ensuite par un reviewer)
    if a.annotated_at is None:
        return "skipped" if a.skipped else "todo"
    if c and c.status in (ConsensusItem.COLLECTING, ConsensusItem.PENDING, ConsensusItem.REJECTED):
        return "consensus"      # en attente des autres annotateurs ou de la décision de l'admin
    if a.rework:
        return "rework"
    last = max(a.reviews.all(), key=lambda t: t.attempt, default=None)
    if last is None:
        return "unreviewed"
    return {"pending": "in_review", "valid": "validated", "invalid": "rework"}[last.verdict]


# ---------- File de l'admin : data passées (skip) ou non validées, à réaffecter ----------
def queue_q():
    """Data en attente d'une décision de l'admin : passées sans avoir été annotées, ou non validées par un reviewer."""
    return (Q(fix_by__isnull=True) & ((Q(skipped=True) & Q(annotated_at__isnull=True)) | Q(rework=True))
            & ~Q(consensus__status=ConsensusItem.TO_ANNOTATOR))


def queue_reason(a):
    return "rejected" if a.rework else "skipped"


@transaction.atomic
def send_to_reviewer(a, reviewer):
    """Le reviewer annote / corrige lui-même la data (elle apparaît dans sa barre « Data to fix »)."""
    project = a.image.project
    project.reviewers.add(reviewer)
    a.fix_reason, a.fix_by, a.skipped, a.fixed_at = queue_reason(a), reviewer, False, None
    a.save(update_fields=["fix_reason", "fix_by", "skipped", "fixed_at"])
    notify([reviewer], f"Item {item_code(a.image)} was sent to you to fix in {project.name}.")


@transaction.atomic
def send_to_annotator(a, annotator):
    """Un autre annotateur (ou le même) prend la data ; il rejoint le projet s'il n'y était pas."""
    project = a.image.project
    if not ProjectMember.objects.filter(project=project, annotator=annotator).exists():
        ProjectMember.objects.create(project=project, annotator=annotator, reviewer=pick_reviewer(project))
    a.annotator, a.fix_by, a.fix_reason, a.skipped = annotator, None, "", False
    a.save(update_fields=["annotator", "fix_by", "fix_reason", "skipped"])
    notify([annotator], f"Item {item_code(a.image)} was assigned to you in {project.name}" + (" (to fix)." if a.rework else "."))


@transaction.atomic
def reviewer_fix(a, reviewer, boxes, seconds=0):
    """Le reviewer rend la data corrigée : elle est validée d'office (verdict « bien annotée » du reviewer)."""
    now = timezone.now()
    if a.annotated_at is None:
        a.first_boxes = boxes
    a.boxes, a.annotated_at, a.rework, a.skipped, a.fixed_at = boxes, a.annotated_at or now, False, False, now
    a.seconds += seconds
    a.attempts += 1
    a.save()
    ReviewTask.objects.create(assignment=a, reviewer=reviewer, attempt=a.attempts, verdict=ReviewTask.VALID,
                              comment="Fixed by the reviewer.", decided_at=now)
    if a.consensus_id:
        from . import consensus
        consensus.resolved_by(a, "reviewer")
        _consensus_hook(a)


# ---------- Scores ----------
def annotator_scores(project, user):
    """Scores d'un annotateur dans un projet.
    · progression (assigned, done, rework, skipped, minutes) : les data dont il est actuellement responsable ;
    · qualité (golden, review) : jugée sur les data dont il a fait la 1re soumission, même si l'admin les a réaffectées ensuite."""
    allp = list(Assignment.objects.filter(image__project=project).filter(Q(annotator=user) | Q(first_annotator=user))
                .select_related("image").prefetch_related("reviews"))
    cur = [a for a in allp if a.annotator_id == user.id and a.fix_by_id is None]
    scored = [a for a in allp if a.first_annotator_id == user.id
              or (a.first_annotator_id is None and a.annotated_at is None and a.annotator_id == user.id and a.fix_by_id is None)]
    done = [a for a in cur if a.annotated_at]
    gold = [a for a in scored if a.image.is_golden]
    # le score golden juge la 1re soumission (avant toute correction demandée par le reviewer)
    gold_ok = sum(1 for a in gold if a.annotated_at and matches(a.first_boxes, a.image.golden_boxes, project.data_type, project.task))
    gold_done = sum(1 for a in gold if a.annotated_at)
    first = [t for a in scored for t in a.reviews.all() if t.attempt == 1]
    sent, valid = len(first), sum(1 for t in first if t.verdict == ReviewTask.VALID)
    gold_pct, review_pct = pct(gold_ok, gold_done), pct(valid, sent)
    parts = [v for v, n in ((gold_pct, gold_done), (review_pct, sent)) if n]  # qualité finale = moyenne des scores disponibles
    return {
        "final": round(sum(parts) / len(parts)) if parts else 0,
        "assigned": len(cur), "done": len(done), "minutes": sum(a.seconds for a in done) // 60,
        "rework": sum(1 for a in cur if a.rework), "skipped": sum(1 for a in cur if a.skipped and not a.annotated_at),
        "sent": sent, "valid": valid, "review": review_pct,                      # score review
        "gold_total": len(gold), "gold_done": gold_done, "gold_ok": gold_ok, "gold": gold_pct,   # score golden
        "points": POINTS["annotation"] * len(done) + POINTS["golden"] * gold_ok + POINTS["review"] * valid,
    }


def global_score(user):
    """UN seul score par annotateur, sur tous ses projets : les golden déjà annotés et les contrôles du reviewer de
    tous ses projets sont additionnés, puis on fait la moyenne des deux taux (comme la qualité finale d'un projet).
    `final` vaut None tant qu'il n'a aucun historique (nouvel annotateur)."""
    projects = Project.objects.filter(Q(members__annotator=user) | Q(images__assignment__first_annotator=user)).distinct()
    tot = {"gold_ok": 0, "gold_done": 0, "valid": 0, "sent": 0, "done": 0, "minutes": 0, "projects": 0}
    for p in projects:
        s = annotator_scores(p, user)
        for k in ("gold_ok", "gold_done", "valid", "sent", "done", "minutes"):
            tot[k] += s[k]
        tot["projects"] += 1 if (s["done"] or s["sent"] or s["gold_done"]) else 0
    gold = pct(tot["gold_ok"], tot["gold_done"]) if tot["gold_done"] else None
    review = pct(tot["valid"], tot["sent"]) if tot["sent"] else None
    parts = [v for v in (gold, review) if v is not None]
    return {"final": round(sum(parts) / len(parts)) if parts else None, "gold": gold, "review": review,
            "gold_n": tot["gold_done"], "review_n": tot["sent"], "done": tot["done"], "minutes": tot["minutes"], "projects": tot["projects"]}


def attach_file(image, name, content):
    """Enregistre le fichier et calcule largeur/hauteur (indispensable pour placer les boîtes)."""
    image.file.save(name, content, save=False)
    if hasattr(image.file.field, "update_dimension_fields"):
        image.file.field.update_dimension_fields(image, force=True)
