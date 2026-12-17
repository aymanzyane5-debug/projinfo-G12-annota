"""Consensus : accord entre plusieurs annotateurs sur une même data.

Procédure de calcul (celle de la documentation Label Studio / HumanSignal « Consensus », https://docs.humansignal.com/guide/stats#Consensus) :
  1. chaque paire d'annotateurs est ramenée à un résultat binaire : « se ressemblent » (1) ou non (0) ;
       · tâches catégorielles (classification, tags) : 1 seulement si les réponses sont identiques, aucun seuil ;
       · tâches non catégorielles (boîtes, polygones, points, mots repérés, transcription, balises temporelles) :
         on calcule une ressemblance continue entre 0 et 1 (IoU, similarité du texte…) et on la compare à un seuil
         défini par l'administrateur (par défaut 50 %) : au-dessus ou égal = 1, en dessous = 0 ;
  2. le consensus de la data est la part des annotateurs qui convergent vers une même réponse, c'est-à-dire le plus grand
     groupe d'annotateurs qui se ressemblent tous deux à deux, divisé par le nombre d'annotateurs.
     Exemples : 3 annotateurs, A=B≠C → 2/3 = 67 % ; tous différents → 1/3 = 33 % ; tous d'accord → 100 %.
     (Pour des réponses catégorielles, c'est exactement « combien ont choisi la réponse la plus fréquente ».)
La ressemblance moyenne de toutes les paires est aussi conservée (« pairwise ») à titre d'information.
"""
from collections import Counter

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import services
from .models import Assignment, ConsensusItem, Project, ProjectMember, User

CATEGORICAL = (Project.CLASSIFY, Project.MULTILABEL)
MAX_PARTICIPANTS = 10


# ---------- Ressemblance de deux annotations (0 à 1) ----------
def seg_iou(a, b):
    """Recouvrement de deux intervalles de temps (secondes), même principe que l'IoU des boîtes."""
    inter = max(0.0, min(a["end"], b["end"]) - max(a["start"], b["start"]))
    union = (a["end"] - a["start"]) + (b["end"] - b["start"]) - inter
    return inter / union if union > 0 else 0.0


def _set_similarity(A, B, overlap):
    """Deux listes d'objets (même classe exigée) : appariement glouton par meilleur recouvrement,
    ressemblance = somme des recouvrements des paires ÷ nombre d'objets de la plus grande liste."""
    if not A and not B:
        return 1.0
    if not A or not B:
        return 0.0
    pairs = sorted(((overlap(x, y), i, j) for i, x in enumerate(A) for j, y in enumerate(B) if x.get("label") == y.get("label")), reverse=True)
    used_a, used_b, total = set(), set(), 0.0
    for s, i, j in pairs:
        if i in used_a or j in used_b:
            continue
        used_a.add(i)
        used_b.add(j)
        total += s
    return total / max(len(A), len(B))


def pair_similarity(task, data_type, A, B):
    """Ressemblance continue entre deux annotations d'une même data."""
    A, B = A or [], B or []
    if task == Project.CLASSIFY:
        return 1.0 if [b.get("label") for b in A] == [b.get("label") for b in B] else 0.0
    if task == Project.MULTILABEL:
        return 1.0 if {b.get("label") for b in A} == {b.get("label") for b in B} else 0.0
    if task == Project.TRANSCRIBE:
        a, b = (A[0] if A else {}), (B[0] if B else {})
        s = services.text_similarity(a.get("text", ""), b.get("text", ""))
        return s if (not a.get("label") or not b.get("label") or a["label"] == b["label"]) else 0.0
    if task == Project.POLYGON:
        return _set_similarity(A, B, services.poly_iou)
    if task == Project.KEYPOINT:
        return _set_similarity(A, B, services.kp_close)
    if task == Project.TIMESTAMP:
        return _set_similarity(A, B, seg_iou)
    return _set_similarity(A, B, services.span_iou if data_type == Project.TEXT else services.iou)


def _max_group(adj, sims):
    """Plus grand groupe d'annotateurs qui se ressemblent tous deux à deux (à égalité : celui dont les ressemblances sont les plus fortes)."""
    best, best_w = [], -1.0

    def grow(cands, cur):
        nonlocal best, best_w
        if not cands:
            w = sum(sims[a][b] for a in cur for b in cur if a < b)
            if len(cur) > len(best) or (len(cur) == len(best) and w > best_w):
                best, best_w = list(cur), w
            return
        for k, v in enumerate(cands):
            grow([u for u in cands[k + 1:] if adj[v][u]], cur + [v])

    grow(list(range(len(adj))), [])
    return sorted(best)


def compute(project, annotations):
    """annotations : liste d'annotations (une par annotateur). Retourne score, groupe, matrice et représentant."""
    n = len(annotations)
    thr = project.consensus_threshold / 100
    categorical = project.task in CATEGORICAL
    sims = [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
    adj = [[i == j for j in range(n)] for i in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            s = pair_similarity(project.task, project.data_type, annotations[i], annotations[j])
            sims[i][j] = sims[j][i] = s
            adj[i][j] = adj[j][i] = (s >= 1.0 - 1e-9) if categorical else (s + 1e-9 >= thr)
    group = _max_group(adj, sims)
    score = services.pct(len(group), n)
    rep = max(group, key=lambda i: (sum(sims[i][j] for j in group if j != i), -i)) if group else 0
    pairs = [sims[i][j] for i in range(n) for j in range(i + 1, n)]
    return {"score": score, "group": group, "representative": rep, "threshold": project.consensus_threshold,
            "categorical": categorical, "avg_similarity": round(100 * sum(pairs) / len(pairs)) if pairs else 100,
            "matrix": [[round(100 * v) for v in row] for row in sims]}


# ---------- Quelles data passent en consensus, et qui les annote ----------
def selected(rank, percent):
    """Répartition régulière : exactement `percent` % des data (rang 0, 1, 2…) sont soumises au consensus."""
    return (rank + 1) * percent // 100 > rank * percent // 100


def participants_wanted(project):
    members = [m for m in project.annotators.filter(is_active=True).exclude(decision="rejected")]
    return min(project.consensus_annotators, MAX_PARTICIPANTS, len(members)), members


@transaction.atomic
def ensure_items(project):
    """(Re)crée les affectations supplémentaires des data en consensus. Appelée après chaque répartition ; sans effet si le consensus est désactivé.
    Seules les data pas encore annotées peuvent entrer en consensus. Retourne le nombre de data concernées."""
    if not project.consensus:
        return 0
    n, members = participants_wanted(project)
    if n < 2:
        return 0
    items = {c.image_id: c for c in project.consensus_items.all()}
    primaries = {}
    for a in Assignment.objects.filter(image__project=project, consensus_extra=False).order_by("id"):
        primaries.setdefault(a.image_id, a)
    load = Counter(Assignment.objects.filter(image__project=project).values_list("annotator_id", flat=True))
    touched = 0
    for rank, img in enumerate(project.images.filter(is_golden=False).order_by("id")):
        prim, item = primaries.get(img.id), items.get(img.id)
        if prim is None:
            continue
        if item is None:
            if not selected(rank, project.consensus_percent) or prim.annotated_at or prim.skipped or prim.fix_by_id:
                continue
            item = ConsensusItem.objects.create(image=img, project=project)
        elif item.status != ConsensusItem.COLLECTING:
            continue
        if prim.consensus_id != item.id:
            prim.consensus = item
            prim.save(update_fields=["consensus"])
        have = set(Assignment.objects.filter(image=img, consensus=item).values_list("annotator_id", flat=True)) | {prim.annotator_id}
        need = n - len(have)
        for m in sorted((m for m in members if m.id not in have), key=lambda m: (load[m.id], m.id))[:max(need, 0)]:
            Assignment.objects.create(image=img, annotator=m, consensus=item, consensus_extra=True)
            load[m.id] += 1
        touched += 1
    return touched


# ---------- Calcul quand tous les annotateurs ont soumis ----------
@transaction.atomic
def refresh_item(item):
    """Calcule le consensus d'une data dès que tous ses annotateurs ont soumis leur annotation."""
    item = ConsensusItem.objects.select_for_update().get(pk=item.pk) if item.pk else item
    if item.status not in (ConsensusItem.COLLECTING, ConsensusItem.PENDING):
        return item
    asg = sorted(item.assignments.select_related("annotator", "image__project"), key=lambda a: (a.consensus_extra, a.id))
    ready = len(asg) >= 2 and all(a.annotated_at and not a.rework and not (a.fix_by_id and not a.fixed_at) for a in asg)
    if not ready:
        if item.status == ConsensusItem.PENDING:
            item.status, item.score = ConsensusItem.COLLECTING, None
            item.save(update_fields=["status", "score"])
        return item
    res = compute(item.project, [a.boxes for a in asg])
    res["participants"] = [{"aid": a.id, "user": a.annotator_id, "extra": a.consensus_extra, "boxes": a.boxes} for a in asg]
    was = item.status
    item.score, item.detail, item.status, item.computed_at = res["score"], res, ConsensusItem.PENDING, timezone.now()
    item.save(update_fields=["score", "detail", "status", "computed_at"])
    if was != ConsensusItem.PENDING:
        services.notify(list(services.managers()), f"Consensus result ready for {services.item_code(item.image)} in {item.project.name}: {item.score}%. Validate it or not.")
    return item


def after_submission(assignment):
    """Appelé après chaque soumission (annotateur ou reviewer) d'une affectation liée à un consensus."""
    if not assignment.consensus_id:
        return
    item = assignment.consensus
    if item.status in (ConsensusItem.COLLECTING, ConsensusItem.PENDING):
        refresh_item(item)


# ---------- Décisions de l'administrateur ----------
def primary_assignment(item):
    return item.assignments.filter(consensus_extra=False).select_related("image__project", "annotator").first()


@transaction.atomic
def decide(item, user, valid):
    """« Validée » : l'annotation du groupe d'accord est retenue. « Non validée » : la data attend d'être orientée (reviewer ou annotateur)."""
    editable = (ConsensusItem.PENDING, ConsensusItem.REJECTED) + ((ConsensusItem.VALIDATED,) if item.final_source == "consensus" else ())
    if item.status not in editable:
        raise ValueError("This item is not waiting for a consensus decision.")
    if valid:
        det = item.detail or {}
        parts = det.get("participants") or []
        rep = det.get("representative", 0)
        item.final_boxes = parts[rep]["boxes"] if rep < len(parts) else []
        item.status, item.final_source = ConsensusItem.VALIDATED, "consensus"
    else:
        item.status, item.final_boxes, item.final_source = ConsensusItem.REJECTED, [], ""
    item.decided_by, item.decided_at = user, timezone.now()
    item.save()
    services.audit(user, "consensus_validated" if valid else "consensus_rejected", f"{services.item_code(item.image)} ({item.project.name}) {item.score}%")
    return item


@transaction.atomic
def send_to_reviewer(item, reviewer, user):
    if item.status != ConsensusItem.REJECTED:
        raise ValueError("Mark the item as not validated first.")
    a = primary_assignment(item)
    a.fix_by, a.fix_reason, a.fixed_at, a.skipped = reviewer, "consensus", None, False
    a.save(update_fields=["fix_by", "fix_reason", "fixed_at", "skipped"])
    item.project.reviewers.add(reviewer)
    item.status, item.sent_to = ConsensusItem.TO_REVIEWER, reviewer
    item.save(update_fields=["status", "sent_to"])
    services.notify([reviewer], f"Consensus item {services.item_code(item.image)} was sent to you in {item.project.name} ({item.score}% agreement): annotate it carefully.")
    services.audit(user, "consensus_sent_to_reviewer", f"{services.item_code(item.image)} → {reviewer.username}")


@transaction.atomic
def send_to_annotator(item, annotator, user):
    if item.status != ConsensusItem.REJECTED:
        raise ValueError("Mark the item as not validated first.")
    if item.assignments.filter(annotator=annotator).exists():
        raise ValueError("This annotator already annotated this item: choose another one.")
    a = primary_assignment(item)
    project = item.project
    if not ProjectMember.objects.filter(project=project, annotator=annotator).exists():
        ProjectMember.objects.create(project=project, annotator=annotator, reviewer=services.pick_reviewer(project))
    a.annotator, a.fix_by, a.fix_reason, a.skipped, a.rework = annotator, None, "", False, True
    a.rework_comment = f"The annotators did not agree on this item (consensus {item.score}%). Please annotate it carefully."
    a.save(update_fields=["annotator", "fix_by", "fix_reason", "skipped", "rework", "rework_comment"])
    item.status, item.sent_to = ConsensusItem.TO_ANNOTATOR, annotator
    item.save(update_fields=["status", "sent_to"])
    services.notify([annotator], f"Consensus item {services.item_code(item.image)} was assigned to you in {project.name} ({item.score}% agreement): annotate it carefully.")
    services.audit(user, "consensus_sent_to_annotator", f"{services.item_code(item.image)} → {annotator.username}")


# ---------- Reprise après le travail du reviewer ou de l'annotateur choisi ----------
def resolved_by(assignment, source):
    """La data envoyée au reviewer (ou à un annotateur puis validée par son reviewer) devient validée avec l'annotation finale."""
    item = assignment.consensus if assignment.consensus_id else None
    if not item or item.status not in (ConsensusItem.TO_REVIEWER, ConsensusItem.TO_ANNOTATOR) or assignment.consensus_extra:
        return
    item.status, item.final_boxes, item.final_source = ConsensusItem.VALIDATED, assignment.boxes, source
    item.save(update_fields=["status", "final_boxes", "final_source"])


# ---------- Classement des annotateurs (écran « Send to Annotator ») ----------
def points_table(exclude_ids=()):
    """Un total de points par annotateur, tous projets confondus (même barème que la page Points)."""
    rows = []
    for u in User.objects.filter(role=User.ANNOTATOR, is_active=True).exclude(decision="rejected"):
        pts = done = 0
        for p in Project.objects.filter(Q(members__annotator=u) | Q(images__assignment__first_annotator=u)).distinct():
            s = services.annotator_scores(p, u)
            pts += s["points"]
            done += s["done"]
        g = services.global_score(u)
        rows.append({"id": u.id, "points": pts, "done": done, "quality": g["final"], "busy": u.id in exclude_ids})
    return rows
