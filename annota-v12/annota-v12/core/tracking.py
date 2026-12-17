"""Suivi de l'avancement des annotateurs : heures de travail, data faites et qualité, jour par jour.

Sources, additionnées par (annotateur, projet, jour) :
  · projets annotés dans Annota : data soumises (1re soumission), temps passé sur les data, temps actif dans
    l'éditeur (pulsations), golden réussis, verdicts du reviewer (rattachés au jour où la data a été annotée) ;
  · projets en « suivi seul » : déclarations journalières (heures, data faites) et contrôle qualité du reviewer.
Qualité d'un jour = contrôles réussis ÷ contrôles (golden + reviewer + contrôle qualité des déclarations)."""
import csv
import io
import math
from collections import defaultdict
from datetime import datetime, time, timedelta

from django.db.models import Q
from django.utils import timezone

from . import services
from .models import Assignment, Project, ProjectMember, ReviewTask, User, WorkLog

FIELDS = ("items", "item_sec", "app_sec", "manual_sec", "gold_done", "gold_ok", "sent", "valid", "checked", "correct", "skips")
LOW_QUALITY, MIN_CHECKS, LOW_TARGET, INACTIVE_DAYS = 80, 5, 70, 3


def parse_period(get):
    """Période demandée (?start=AAAA-MM-JJ&end=… ou ?days=N) ; par défaut les 14 derniers jours."""
    today = timezone.localdate()

    def d(k):
        try:
            return datetime.strptime(get.get(k, ""), "%Y-%m-%d").date()
        except ValueError:
            return None
    end = min(d("end") or today, today)
    try:
        days = min(max(int(get.get("days") or 14), 1), 366)
    except ValueError:
        days = 14
    start = d("start") or end - timedelta(days=days - 1)
    if start > end:
        start, end = end, start
    if (end - start).days > 365:
        start = end - timedelta(days=365)
    return start, end


def _bounds(start, end):
    tz = timezone.get_current_timezone()
    return datetime.combine(start, time.min, tz), datetime.combine(end + timedelta(days=1), time.min, tz)


def _day(dt):
    return timezone.localtime(dt).date()


def scope(user, project_id=None, user_id=None):
    """(projets, annotateurs) visibles : tout pour l'admin, ses annotateurs pour un reviewer, lui-même pour un annotateur."""
    if user.is_manager:
        projects = Project.objects.all()
        members = ProjectMember.objects.all()
    elif user.role == User.REVIEWER:
        members = ProjectMember.objects.filter(reviewer=user)
        projects = Project.objects.filter(members__reviewer=user).distinct()
    else:
        members = ProjectMember.objects.filter(annotator=user)
        projects = user.projects.all()
    if project_id:
        projects, members = projects.filter(pk=project_id), members.filter(project_id=project_id)
    if user_id and (user.is_manager or user.role == User.REVIEWER):
        members = members.filter(annotator_id=user_id)
    members = list(members.select_related("annotator", "project", "reviewer"))
    return list(projects), members


def collect(projects, user_ids, start, end):
    """{(user_id, project_id, date): {champ: valeur}} sur la période."""
    lo, hi = _bounds(start, end)
    pids = [p.id for p in projects]
    acc = defaultdict(lambda: dict.fromkeys(FIELDS, 0))
    for a in (Assignment.objects.filter(image__project_id__in=pids, first_annotator_id__in=user_ids, annotated_at__gte=lo, annotated_at__lt=hi)
              .select_related("image", "image__project")):
        r = acc[(a.first_annotator_id, a.image.project_id, _day(a.annotated_at))]
        r["items"] += 1
        r["item_sec"] += a.seconds
        if a.image.is_golden:
            r["gold_done"] += 1
            r["gold_ok"] += services.matches(a.first_boxes, a.image.golden_boxes, a.image.project.data_type, a.image.project.task)
    for t in (ReviewTask.objects.filter(attempt=1, assignment__image__project_id__in=pids, assignment__first_annotator_id__in=user_ids,
                                        assignment__annotated_at__gte=lo, assignment__annotated_at__lt=hi)
              .exclude(verdict=ReviewTask.PENDING).select_related("assignment", "assignment__image")):
        r = acc[(t.assignment.first_annotator_id, t.assignment.image.project_id, _day(t.assignment.annotated_at))]
        r["sent"] += 1
        r["valid"] += t.verdict == ReviewTask.VALID
    for a in Assignment.objects.filter(image__project_id__in=pids, annotator_id__in=user_ids, skipped_at__gte=lo, skipped_at__lt=hi).values(
            "annotator_id", "image__project_id", "skipped_at", "skip_count"):
        acc[(a["annotator_id"], a["image__project_id"], _day(a["skipped_at"]))]["skips"] += a["skip_count"] or 1
    for w in WorkLog.objects.filter(project_id__in=pids, user_id__in=user_ids, date__gte=start, date__lte=end):
        r = acc[(w.user_id, w.project_id, w.date)]
        if w.source == WorkLog.APP:
            r["app_sec"] += w.seconds
        elif w.status != "rejected":
            r["manual_sec"] += w.seconds
            r["items"] += w.items
            r["checked"] += w.checked
            r["correct"] += w.correct
    return acc


def derive(r):
    """Indicateurs calculés d'un regroupement de compteurs."""
    sec = max(r["app_sec"], r["item_sec"]) + r["manual_sec"]
    checks, ok = r["gold_done"] + r["sent"] + r["checked"], r["gold_ok"] + r["valid"] + r["correct"]
    return {"hours": round(sec / 3600, 2), "seconds": sec, "items": r["items"], "checks": checks, "ok": ok,
            "quality": services.pct(ok, checks) if checks else None,
            "per_hour": round(r["items"] / (sec / 3600), 1) if sec >= 60 and r["items"] else None,
            "sec_per_item": round(sec / r["items"]) if r["items"] and sec else None,
            "gold": services.pct(r["gold_ok"], r["gold_done"]) if r["gold_done"] else None, "gold_n": r["gold_done"],
            "review": services.pct(r["valid"], r["sent"]) if r["sent"] else None, "review_n": r["sent"],
            "qc": services.pct(r["correct"], r["checked"]) if r["checked"] else None, "qc_n": r["checked"],
            "rework": r["sent"] - r["valid"], "skips": r["skips"]}


def _add(dst, src):
    for k in FIELDS:
        dst[k] += src[k]


def _remaining(p):
    if p.mode == Project.TRACK:
        done = sum(w.items for w in p.worklogs.filter(source=WorkLog.MANUAL).exclude(status="rejected"))
        return p.target_items, done
    # consensus : chaque data est annotée plusieurs fois, les affectations supplémentaires comptent dans le volume à produire
    return p.images.count() + Assignment.objects.filter(image__project=p, consensus_extra=True).count(), Assignment.objects.filter(image__project=p, annotated_at__isnull=False).count()


def forecast(projects):
    """Vitesse sur 7 jours, date de fin prévue et retard éventuel par projet."""
    today, out = timezone.localdate(), []
    lo, hi = _bounds(today - timedelta(days=6), today)
    for p in projects:
        target, done = _remaining(p)
        if p.mode == Project.TRACK:
            week = sum(w.items for w in p.worklogs.filter(source=WorkLog.MANUAL, date__gte=today - timedelta(days=6)).exclude(status="rejected"))
        else:
            week = Assignment.objects.filter(image__project=p, annotated_at__gte=lo, annotated_at__lt=hi).count()
        vel, left = round(week / 7, 1), max(target - done, 0)
        eta = None if not left else (today + timedelta(days=math.ceil(left / vel)) if vel else None)
        late = bool(left and p.end_date and (eta is None or eta > p.end_date) and p.state == "active")
        out.append({"id": p.id, "name": p.name, "mode": p.mode, "state": p.state, "target": target, "done": done, "remaining": left,
                    "progress": services.pct(min(done, target), target) if target else 0, "velocity": vel,
                    "eta": str(eta) if eta else ("done" if target and not left else ""), "end": str(p.end_date or ""), "late": late,
                    "needed": (math.ceil(left / max((p.end_date - today).days + 1, 1)) if left and p.end_date and p.end_date >= today else None)})
    return out


def performance(viewer, get):
    """Données de la page « Performance » (et « My Progress » pour un annotateur)."""
    start, end = parse_period(get)
    pid = int(get["project"]) if str(get.get("project", "")).isdigit() else None
    uid = int(get["user"]) if str(get.get("user", "")).isdigit() else None
    projects, members = scope(viewer, pid, uid)
    NM = {u.id: u.display_name for u in User.objects.all()}
    uids = sorted({m.annotator_id for m in members})
    acc = collect(projects, uids, start, end)
    days = [start + timedelta(days=k) for k in range((end - start).days + 1)]
    allowed = {(m.annotator_id, m.project_id) for m in members}
    per_user, per_user_day, team_day = defaultdict(lambda: dict.fromkeys(FIELDS, 0)), defaultdict(lambda: dict.fromkeys(FIELDS, 0)), defaultdict(lambda: dict.fromkeys(FIELDS, 0))
    per_user_proj = defaultdict(lambda: dict.fromkeys(FIELDS, 0))
    for (u, p, d), r in acc.items():
        if (u, p) not in allowed:
            continue
        _add(per_user[u], r)
        _add(per_user_day[(u, d)], r)
        _add(team_day[d], r)
        _add(per_user_proj[(u, p)], r)
    pmap = {p.id: p for p in projects}
    targets = defaultdict(list)  # objectif journalier de chaque projet de l'annotateur (atteinte calculée projet par projet)
    for m in members:
        if m.project_id in pmap and pmap[m.project_id].daily_target:
            targets[m.annotator_id].append(m.project_id)
    proj_days = defaultdict(set)
    for (u, p, d), r in acc.items():
        if (u, p) in allowed and (r["items"] or r["app_sec"] or r["manual_sec"]):
            proj_days[(u, p)].add(d)

    def attainment(u):
        rates = [per_user_proj[(u, p)]["items"] / len(proj_days[(u, p)]) / pmap[p].daily_target for p in targets[u] if proj_days[(u, p)]]
        return round(100 * sum(rates) / len(rates)) if rates else None
    hour_t = defaultdict(float)
    for m in members:
        if m.project_id in pmap:
            hour_t[m.annotator_id] = max(hour_t[m.annotator_id], float(pmap[m.project_id].daily_hours or 0))
    today, rows = timezone.localdate(), []
    last_seen = {}
    for m in members:  # dernier jour d'activité, toutes périodes confondues
        a = Assignment.objects.filter(first_annotator_id=m.annotator_id, image__project_id=m.project_id).order_by("-annotated_at").values_list("annotated_at", flat=True).first()
        w = WorkLog.objects.filter(user_id=m.annotator_id, project_id=m.project_id).order_by("-date").values_list("date", flat=True).first()
        cand = [x for x in (a and _day(a), w) if x]
        if cand:
            last_seen[m.annotator_id] = max(cand + ([last_seen[m.annotator_id]] if m.annotator_id in last_seen else []))
    for u in uids:
        tot = derive(per_user[u])
        series = [{"date": str(d), **{k: v for k, v in derive(per_user_day[(u, d)]).items() if k in ("hours", "items", "quality", "checks", "per_hour")}} for d in days]
        active = [s for s in series if s["items"] or s["hours"]]
        avg_items = round(sum(s["items"] for s in active) / len(active), 1) if active else 0
        avg_hours = round(sum(s["hours"] for s in active) / len(active), 2) if active else 0
        streak = 0
        for s in reversed(series):
            if s["items"] or s["hours"]:
                streak += 1
            elif s["date"] != str(today):
                break
        rows.append({"id": u, "name": NM.get(u, "?"), **tot, "active_days": len(active), "avg_items_day": avg_items, "avg_hours_day": avg_hours,
                     "target": pmap[targets[u][0]].daily_target if len(targets[u]) == 1 else 0, "hours_target": hour_t[u], "attainment": attainment(u),
                     "streak": streak, "last_active": str(last_seen.get(u, "")),
                     "projects": [{"id": p, "name": pmap[p].name, "target": pmap[p].daily_target, "active_days": len(proj_days[(u, p)]),
                                   "attainment": services.pct(per_user_proj[(u, p)]["items"] / len(proj_days[(u, p)]), pmap[p].daily_target) if pmap[p].daily_target and proj_days[(u, p)] else None, **{k: v for k, v in derive(per_user_proj[(u, p)]).items() if k in ("hours", "items", "quality", "checks")}}
                                  for (uu, p) in sorted(allowed) if uu == u and p in pmap],
                     "days": series})
    rows.sort(key=lambda r: (-r["items"], r["name"].lower()))
    team = [{"date": str(d), **{k: v for k, v in derive(team_day[d]).items() if k in ("hours", "items", "quality", "checks")},
             "active": sum(1 for u in uids if per_user_day[(u, d)]["items"] or derive(per_user_day[(u, d)])["seconds"])} for d in days]
    total = dict.fromkeys(FIELDS, 0)
    for u in uids:
        _add(total, per_user[u])
    fc = forecast(projects)
    alerts = []
    for r in rows:
        if r["quality"] is not None and r["checks"] >= MIN_CHECKS and r["quality"] < LOW_QUALITY:
            alerts.append({"level": "er", "kind": "quality", "user": r["id"], "text": f"{r['name']}: quality {r['quality']}% on {r['checks']} checks (below {LOW_QUALITY}%)."})
        if r["attainment"] is not None and r["attainment"] < LOW_TARGET:
            alerts.append({"level": "wa", "kind": "target", "user": r["id"], "text": f"{r['name']}: {r['attainment']}% of the daily target on average (items per active day ÷ target of each project)."})
        ls = last_seen.get(r["id"])
        live = [m for m in members if m.annotator_id == r["id"] and m.project_id in pmap and pmap[m.project_id].state == "active"]
        if live and (ls is None or (today - ls).days >= INACTIVE_DAYS):
            alerts.append({"level": "wa", "kind": "inactive", "user": r["id"],
                           "text": f"{r['name']}: no activity " + (f"since {ls} ({(today - ls).days} days)." if ls else "yet.")})
    for f in fc:
        if f["late"]:
            alerts.append({"level": "er", "kind": "late", "project": f["id"],
                           "text": f"{f['name']}: at {f['velocity']} items/day the project ends {f['eta'] or 'never'}, after its deadline {f['end']}" +
                                   (f" — {f['needed']} items/day are needed." if f["needed"] else ".")})
    return {"start": str(start), "end": str(end), "days": [str(d) for d in days], "today": str(today),
            "projects": [{"id": p.id, "name": p.name, "mode": p.mode, "daily_target": p.daily_target, "daily_hours": float(p.daily_hours)} for p in projects],
            "users": [{"id": u, "name": NM.get(u, "?")} for u in sorted({m.annotator_id for m in scope(viewer, pid)[1]}, key=lambda x: NM.get(x, "").lower())],
            "total": {**derive(total), "annotators": len(uids), "active_annotators": sum(1 for r in rows if r["active_days"])},
            "team": team, "rows": rows, "forecast": fc, "alerts": alerts}


def timesheet_csv(viewer, get):
    """Feuille de temps : une ligne par annotateur, projet et jour (période et filtres de la page Performance)."""
    start, end = parse_period(get)
    pid = int(get["project"]) if str(get.get("project", "")).isdigit() else None
    uid = int(get["user"]) if str(get.get("user", "")).isdigit() else None
    projects, members = scope(viewer, pid, uid)
    allowed = {(m.annotator_id, m.project_id) for m in members}
    NM, PN = {u.id: u.display_name for u in User.objects.all()}, {p.id: p.name for p in projects}
    logs = {(w.user_id, w.project_id, w.date): w for w in WorkLog.objects.filter(project__in=projects, source=WorkLog.MANUAL, date__gte=start, date__lte=end)}
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["date", "annotator", "project", "hours", "items", "items_per_hour", "sec_per_item", "checks", "correct", "quality_pct",
                "golden_pct", "review_pct", "qc_pct", "skips", "source", "status", "note"])
    for (u, p, d), r in sorted(collect(projects, sorted({m.annotator_id for m in members}), start, end).items(), key=lambda kv: (kv[0][2], NM.get(kv[0][0], ""), kv[0][1] or 0)):
        if (u, p) not in allowed:
            continue
        x, lg = derive(r), logs.get((u, p, d))
        w.writerow([d, NM.get(u, ""), PN.get(p, ""), x["hours"], x["items"], x["per_hour"] or "", x["sec_per_item"] or "", x["checks"], x["ok"],
                    "" if x["quality"] is None else x["quality"], "" if x["gold"] is None else x["gold"], "" if x["review"] is None else x["review"],
                    "" if x["qc"] is None else x["qc"], x["skips"], "declared" if lg else "annota", lg.status if lg else "", lg.note if lg else ""])
    return out.getvalue().encode("utf-8-sig"), f"timesheet_{start}_{end}.csv"


def heartbeat(user, project, seconds):
    """Ajoute du temps actif (≤ 90 s par pulsation) au journal du jour."""
    seconds = min(max(int(seconds or 0), 0), 90)
    if not seconds:
        return 0
    log, _ = WorkLog.objects.get_or_create(user=user, project=project, date=timezone.localdate(), source=WorkLog.APP)
    WorkLog.objects.filter(pk=log.pk).update(seconds=log.seconds + seconds)
    return log.seconds + seconds


def can_qc(viewer, log):
    return viewer.is_manager or ProjectMember.objects.filter(project=log.project, annotator=log.user, reviewer=viewer).exists()


def log_dict(w, NM):
    return {"id": w.id, "user_id": w.user_id, "user": NM.get(w.user_id, ""), "project_id": w.project_id, "project": w.project.name,
            "date": str(w.date), "hours": round(w.seconds / 3600, 2), "items": w.items, "note": w.note, "checked": w.checked, "correct": w.correct,
            "quality": services.pct(w.correct, w.checked) if w.checked else None, "qc_by": NM.get(w.qc_by_id, ""), "qc_comment": w.qc_comment,
            "status": w.status}


def quality_watch(assignment):
    """Après un verdict : prévient l'admin (une fois par jour) si le score review d'un annotateur passe sous le seuil."""
    from django.core.cache import cache
    a = assignment
    user = a.first_annotator or a.annotator
    first = ReviewTask.objects.filter(attempt=1, assignment__first_annotator=user, assignment__image__project=a.image.project).exclude(verdict=ReviewTask.PENDING)
    n = first.count()
    if n < MIN_CHECKS:
        return
    score = services.pct(first.filter(verdict=ReviewTask.VALID).count(), n)
    key = f"qwatch:{user.id}:{a.image.project_id}:{timezone.localdate()}"
    if score < LOW_QUALITY and not cache.get(key):
        cache.set(key, 1, 86400)
        services.notify(list(services.managers()), f"Quality alert: {user.display_name} is at {score}% review score in {a.image.project.name} ({n} checks).")
