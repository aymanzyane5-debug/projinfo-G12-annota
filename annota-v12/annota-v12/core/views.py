"""API JSON consommée par l'interface (core/frontend/app.html). Une vue = une action de la maquette."""
import csv
import hashlib
import io
import json
import mimetypes
import os
import re
import zipfile
from collections import Counter
from functools import wraps
from pathlib import Path

from django.conf import settings
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.password_validation import validate_password
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import F, Q
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.timesince import timesince
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST
from PIL import Image as PILImage, ImageOps

from . import audio, consensus, exports, services, tracking
from .models import (AuditLog, Assignment, AudioFile, AudioSegment, AudioSpeaker, AudioTranscription, ConsensusItem,
                     Image, Notification, Project, ProjectMember, ReviewTask, TranscriptionJob, User, WorkLog)

TEXT_KEYS = ("text", "texte", "content", "comment", "message", "sentence", "review")
ID_KEYS = ("id", "name", "filename", "file", "text_id")

FRONT = Path(__file__).parent / "frontend" / "app.html"
pct, audit = services.pct, services.audit
IMG_EXT, IMG_FORMATS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}, {"JPEG", "PNG", "WEBP", "BMP"}
TEXT_EXT = {".txt", ".csv", ".tsv", ".json", ".jsonl"}
AUDIO_EXT = {".mp3", ".wav", ".ogg", ".m4a", ".flac"}
MAX_IMG, MAX_ZIP_ENTRIES, MAX_ZIP_TOTAL = 25 * 1024 * 1024, 5000, 4 * 1024 ** 3
MAX_TEXT_FILE, MAX_TEXT_CHARS = 25 * 1024 * 1024, 20000     # taille d'un fichier de textes / longueur maximale d'un texte
MAX_FAILS, LOCK_SECONDS = 5, 900


def err(msg, status=400):
    return JsonResponse({"error": msg}, status=status)


def body(request):
    try:
        return json.loads(request.body or b"{}")
    except ValueError:
        return {}


def api(*roles):
    def deco(view):
        @wraps(view)
        def wrapper(request, *a, **kw):
            u = request.user
            if not u.is_authenticated:
                return err("Please sign in.", 401)
            if roles and not (("admin" in roles and u.is_manager) or u.role in roles):
                return err("You are not allowed to do this.", 403)
            return view(request, *a, **kw)
        return wrapper
    return deco


@ensure_csrf_cookie
def index(request):
    return HttpResponse(FRONT.read_text(encoding="utf-8"))


def healthz(request):
    User.objects.exists()  # vérifie l'accès à la base
    return JsonResponse({"status": "ok"})


# ---------- Images : servies uniquement aux personnes autorisées ----------
def thumb_path(img, w):
    return Path(settings.MEDIA_ROOT) / "thumbs" / f"{img.id}_{w}.jpg"


def _ranged_file(request, path, ctype):
    """Fichier audio avec requêtes « Range » (réponse 206) : sans elles, le navigateur ne peut pas se déplacer dans l'enregistrement."""
    import os, re
    size = os.path.getsize(path)
    m = re.match(r"bytes=(\d*)-(\d*)$", request.headers.get("Range", "").strip())
    if not m or (m.group(1) == "" and m.group(2) == ""):
        resp = FileResponse(open(path, "rb"), content_type=ctype)
        resp["Accept-Ranges"] = "bytes"
        return resp
    if m.group(1) == "":  # « les N derniers octets »
        start, end = max(0, size - int(m.group(2))), size - 1
    else:
        start, end = int(m.group(1)), int(m.group(2)) if m.group(2) else size - 1
    if start >= size or start > end:
        resp = HttpResponse(status=416)
        resp["Content-Range"] = f"bytes */{size}"
        return resp
    end = min(end, size - 1, start + 8 * 1024 * 1024 - 1)  # tranches de 8 Mo au plus
    with open(path, "rb") as f:
        f.seek(start)
        data = f.read(end - start + 1)
    resp = HttpResponse(data, status=206, content_type=ctype)
    resp["Content-Range"] = f"bytes {start}-{end}/{size}"
    resp["Accept-Ranges"] = "bytes"
    return resp


def image_file(request, pk):
    """Sert l'image (ou une miniature ?w=360 mise en cache) uniquement aux personnes autorisées."""
    u = request.user
    if not u.is_authenticated:
        return HttpResponse(status=401)
    img = get_object_or_404(Image, pk=pk)
    allowed = u.is_manager or Assignment.objects.filter(image=img).filter(Q(annotator=u) | Q(fix_by=u)).exists() or \
        ReviewTask.objects.filter(assignment__image=img, reviewer=u).exists()
    if not allowed or not img.file:
        raise Http404
    w = request.GET.get("w", "")
    if w.isdigit() and 32 <= int(w) <= 1600 and img.project.data_type != Project.AUDIO:
        tp = thumb_path(img, int(w))
        if not tp.exists():
            tp.parent.mkdir(parents=True, exist_ok=True)
            with PILImage.open(img.file.path) as im:
                im.thumbnail((int(w), int(w)))
                im.convert("RGB").save(tp, "JPEG", quality=80)
        resp = FileResponse(open(tp, "rb"), content_type="image/jpeg")
    else:
        ctype = mimetypes.guess_type(img.file.name)[0] or "audio/mpeg"
        resp = _ranged_file(request, img.file.path, ctype) if img.project.data_type == Project.AUDIO else FileResponse(open(img.file.path, "rb"), content_type=ctype)
    resp["Cache-Control"] = "private, max-age=3600"
    resp["X-Content-Type-Options"] = "nosniff"
    return resp


def img_url(image):
    return f"/img/{image.id}/"


def audio_duration(image):
    """Durée (s) d'une data audio, 0 pour les autres types."""
    try:
        return float(image.audio.duration)
    except (AudioFile.DoesNotExist, AttributeError):
        return 0.0


def thumb_url(image):
    return img_url(image) if image.project.data_type == Project.AUDIO else f"/img/{image.id}/?w=360"


# ---------- Authentification / compte ----------
def _client_ip(request):
    if settings.TRUST_PROXY and request.META.get("HTTP_X_FORWARDED_FOR"):
        return request.META["HTTP_X_FORWARDED_FOR"].split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "")


def _pw_error(pw):
    try:
        validate_password(pw)
    except ValidationError as e:
        return " ".join(e.messages)


@require_POST
def api_login(request):
    d = body(request)
    ident = (d.get("username") or "").strip()
    key = f"login-fail:{_client_ip(request)}:{ident.lower()}"
    fails = cache.get(key, 0)
    if fails >= MAX_FAILS:
        return err("Too many failed attempts. Try again in 15 minutes.", 429)
    u = User.objects.filter(username__iexact=ident).first() or (User.objects.filter(email__iexact=ident).first() if "@" in ident else None)
    user = authenticate(request, username=u.username if u else ident, password=d.get("password") or "")
    if not user:
        cache.set(key, fails + 1, LOCK_SECONDS)
        if fails + 1 == MAX_FAILS:
            audit(None, "login_locked", f"{ident} from {_client_ip(request)}")
        return err("Invalid username or password, or the account is disabled.")
    cache.delete(key)
    login(request, user)
    return JsonResponse({"ok": True})


@require_POST
def api_logout(request):
    logout(request)
    return JsonResponse({"ok": True})


def _drop_sessions(user):
    for s in Session.objects.filter(expire_date__gte=timezone.now()):
        if s.get_decoded().get("_auth_user_id") == str(user.pk):
            s.delete()


@require_POST
@api()
def api_logout_all(request):
    _drop_sessions(request.user)
    return JsonResponse({"ok": True})


def _check_email(email, user=None):
    if not email:
        return None
    try:
        validate_email(email)
    except ValidationError:
        return "This email address is not valid."
    if User.objects.filter(email__iexact=email).exclude(pk=getattr(user, "pk", None)).exists():
        return "This email address is already used by another account."


@require_POST
@api()
def api_profile(request):
    d, u = body(request), request.user
    email = (d.get("email") or "").strip()
    bad = _check_email(email, u)
    if bad:
        return err(bad)
    u.email, u.phone = email, (d.get("phone") or "").strip()[:30]
    u.save(update_fields=["email", "phone"])
    return JsonResponse({"ok": True})


@require_POST
@api()
def api_password(request):
    d, u = body(request), request.user
    if not u.check_password(d.get("old") or ""):
        return err("Current password is incorrect.")
    bad = _pw_error(d.get("new") or "")
    if bad:
        return err(bad)
    u.set_password(d["new"])
    u.save()
    update_session_auth_hash(request, u)
    audit(u, "password_changed")
    return JsonResponse({"ok": True})


@require_POST
@api()
def api_notifs_read(request):
    request.user.notifications.update(read=True)
    return JsonResponse({"ok": True})


# ---------- État complet de l'interface, selon le rôle ----------
def _status(p, assigned, done, rework):
    if p.state != "active":
        return p.get_state_display()
    if p.mode == Project.TRACK:
        return "Done" if p.target_items and done >= p.target_items else "Active"
    return "Planned" if not assigned else ("Done" if done == assigned and not rework else "Active")


def _ago(dt):
    t = timesince(dt, depth=1)
    return "just now" if t.startswith("0") else t.replace("\xa0", " ") + " ago"


def name_map():
    """Nom affiché de chaque compte ; en cas d'homonymes, l'identifiant est ajouté pour les distinguer."""
    users = list(User.objects.all())
    count = Counter(u.display_name.lower() for u in users)
    return {u.id: u.display_name if count[u.display_name.lower()] == 1 else f"{u.display_name} ({u.username})" for u in users}


SC_KEYS = ("assigned", "done", "gold", "gold_ok", "gold_total", "review", "valid", "sent", "final", "minutes", "rework", "skipped")


def _fix_item(a, NM):
    """Data à corriger par un reviewer (barres « Data to fix » et « Consensus »)."""
    img = a.image
    d = {"aid": a.id, "code": services.item_code(img), "name": img.original_name, "kind": img.project.data_type, "task": img.project.task,
         "reason": a.fix_reason or services.queue_reason(a), "by": NM[a.annotator_id], "comment": a.rework_comment if a.rework else "",
         "url": img_url(img) if img.file else "", "turl": thumb_url(img) if img.file else "", "w": img.width, "h": img.height,
         "text": img.text, "boxes": a.boxes if a.annotated_at else [], "duration": audio_duration(img)}
    c = a.consensus if a.consensus_id else None
    if c and a.fix_reason == "consensus":
        d["cons"] = {"score": c.score, "parts": [{"name": NM.get(p["user"], "?"), "boxes": p["boxes"]} for p in (c.detail or {}).get("participants", [])]}
    return d


@require_GET
@api()
def api_state(request):
    u, NM = request.user, name_map()
    mgr, rev = u.is_manager, u.role == User.REVIEWER and not u.is_manager
    if mgr:
        projects = list(Project.objects.all())
    elif rev:
        projects = list(Project.objects.filter(Q(members__reviewer=u) | Q(reviewers=u)).distinct())
    else:
        projects = list(u.projects.all())
    st = {"projects": [], "ap": {}, "tm": {}, "my": {}, "reviews": {}, "team": {}, "fixes": {}, "cfixes": {}}
    points = {}
    for i, p in enumerate(projects):
        ms = list(p.members.select_related("annotator", "reviewer"))
        shown = ms if mgr else [m for m in ms if (m.reviewer_id == u.id if rev else m.annotator_id == u.id)]
        sc = {m.annotator_id: services.annotator_scores(p, m.annotator) for m in shown}
        tot = lambda k: sum(s[k] for s in sc.values())
        if p.mode == Project.TRACK:  # suivi seul : volume et qualité viennent des déclarations
            shown_ids = {m.annotator_id for m in shown}
            logs = [w for w in p.worklogs.filter(source=WorkLog.MANUAL).exclude(status="rejected") if mgr or w.user_id in shown_ids]
            for m in shown:
                mine = [w for w in logs if w.user_id == m.annotator_id]
                s = sc[m.annotator_id]
                s.update(done=sum(w.items for w in mine), minutes=sum(w.seconds for w in mine) // 60, sent=sum(w.checked for w in mine),
                         valid=sum(w.correct for w in mine))
                s["review"] = pct(s["valid"], s["sent"])
                s["final"] = s["review"] if s["sent"] else 0
                s["points"] = services.POINTS["annotation"] * s["done"] + services.POINTS["review"] * s["valid"]
        for m in shown:
            points[m.annotator_id] = points.get(m.annotator_id, 0) + sc[m.annotator_id]["points"]
        st["projects"].append({
            "id": p.id, "name": p.name, "client": p.client, "status": _status(p, tot("assigned"), tot("done"), tot("rework")),
            "data_type": p.data_type, "task": p.task, "state": p.state, "instructions": p.instructions, "review_every": p.review_every,
            "start": str(p.start_date or ""), "end": str(p.end_date or ""),
            "target": (p.target_items if p.mode == Project.TRACK else p.images.count() + Assignment.objects.filter(image__project=p, consensus_extra=True).count() if mgr else tot("assigned")), "done": tot("done"),
            "mode": p.mode, "target_items": p.target_items, "daily_target": p.daily_target, "daily_hours": float(p.daily_hours),
            "consensus": p.consensus, "consensus_annotators": p.consensus_annotators, "consensus_percent": p.consensus_percent,
            "consensus_threshold": p.consensus_threshold, "consensus_min": p.consensus_min,
            "unassigned": p.images.filter(assignment__isnull=True).count() if mgr else 0,
            "qg": pct(tot("gold_ok"), tot("gold_total")), "qr": pct(tot("valid"), tot("sent")),
            "annotators": [NM[m.annotator_id] for m in shown], "labels": p.label_list})
        s_ = lambda m: sc[m.annotator_id]
        st["ap"][i] = {NM[m.annotator_id]: [s_(m)["done"], s_(m)["gold"], s_(m)["review"], s_(m)["gold_ok"], s_(m)["gold_total"],
                                           s_(m)["valid"], s_(m)["sent"], s_(m)["assigned"], s_(m)["final"]] for m in shown}
        st["tm"][i] = {NM[m.annotator_id]: s_(m)["minutes"] for m in shown}
        if not mgr and not rev:
            s = sc[u.id]
            st["my"][i] = [s["done"], s["assigned"], [s["gold"]] * 2, [s["review"]] * 2,
                           {k: s[k] for k in ("gold_ok", "gold_total", "valid", "sent", "final", "minutes", "skipped")}, s["rework"]]
        if mgr:
            st["team"][i] = {
                "reviewers": [{"id": r.id, "name": NM[r.id], "annotators": sum(1 for m in ms if m.reviewer_id == r.id)}
                              for r in p.reviewers.all()],
                "members": [{"id": m.annotator_id, "name": NM[m.annotator_id], "reviewer_id": m.reviewer_id,
                             "reviewer": NM[m.reviewer_id], **{k: s_(m)[k] for k in SC_KEYS}} for m in ms]}
        if rev:
            tasks = ReviewTask.objects.filter(reviewer=u, assignment__image__project=p).select_related(
                "assignment__image", "assignment__annotator")
            st["reviews"][i] = [{
                "id": services.item_code(t.assignment.image) + (f"-{t.attempt}" if t.attempt > 1 else ""), "tid": t.id, "attempt": t.attempt,
                "kind": p.data_type, "task": p.task, "text": t.assignment.image.text, "duration": audio_duration(t.assignment.image),
                "by": NM[t.assignment.annotator_id], "url": img_url(t.assignment.image), "turl": thumb_url(t.assignment.image), "w": t.assignment.image.width,
                "h": t.assignment.image.height, "boxes": t.assignment.boxes,
                "golden": t.assignment.image.golden_boxes if t.assignment.image.is_golden else None,
                "verdict": {"valid": "good", "invalid": "bad"}.get(t.verdict), "comment": t.comment} for t in tasks]
            # data que l'admin a renvoyées à ce reviewer : il les annote / corrige lui-même
            fx = Assignment.objects.filter(fix_by=u, fixed_at__isnull=True, image__project=p).select_related("image", "annotator", "consensus")
            st["fixes"][i] = [_fix_item(a, NM) for a in fx.exclude(fix_reason="consensus")]
            st["cfixes"][i] = [_fix_item(a, NM) for a in fx.filter(fix_reason="consensus")]  # données envoyées par l'admin après un consensus insuffisant
            # data passées par ses annotateurs : il peut les prendre pour les annoter lui-même
            sk = Assignment.objects.filter(image__project=p, annotator__memberships__reviewer=u, annotator__memberships__project=p,
                                           skipped=True, annotated_at__isnull=True, fix_by__isnull=True).select_related("image", "annotator")
            st.setdefault("skipped_open", {})[i] = [{"aid": a.id, "code": services.item_code(a.image), "by": NM[a.annotator_id], "skips": a.skip_count,
                                                     "kind": p.data_type, "task": p.task, "text": a.image.text[:200],
                                                     "turl": thumb_url(a.image) if a.image.file else "", "w": a.image.width, "h": a.image.height} for a in sk]
    everyone = list(User.objects.filter(role=User.ANNOTATOR)) if mgr else [u]
    today = timezone.localdate()
    st.update({
        "me": {"id": u.id, "name": NM[u.id], "first": u.first_name or u.username, "full": NM[u.id],
               "email": u.email, "phone": u.phone, "role": u.ui_role},
        "annotators": [{"id": a.id, "name": NM[a.id]} for a in everyone if a.is_active],
        "pts": {NM[a.id]: points.get(a.id, 0) for a in everyone},
        "dec": {NM[a.id]: a.decision for a in everyone},
        "today": Assignment.objects.filter(annotator=u, annotated_at__date=today).count() + sum(
            WorkLog.objects.filter(user=u, date=today, source=WorkLog.MANUAL).values_list("items", flat=True)),
        "today_seconds": sum(WorkLog.objects.filter(user=u, date=today).values_list("seconds", flat=True)),
        "pending_qc": (WorkLog.objects.filter(source=WorkLog.MANUAL, status="submitted").filter(
            Q() if mgr else Q(project__members__reviewer=u, project__members__annotator=F("user"))).distinct().count() if (mgr or rev) else 0),
        "reviewed_today": ReviewTask.objects.filter(reviewer=u, decided_at__date=today).count(),
        "review_stats": ({
            "total": ReviewTask.objects.filter(reviewer=u).exclude(verdict=ReviewTask.PENDING).count(),
            "good": ReviewTask.objects.filter(reviewer=u, verdict=ReviewTask.VALID).count(),
            "bad": ReviewTask.objects.filter(reviewer=u, verdict=ReviewTask.INVALID).count(),
            "today_good": ReviewTask.objects.filter(reviewer=u, verdict=ReviewTask.VALID, decided_at__date=today).count(),
            "today_bad": ReviewTask.objects.filter(reviewer=u, verdict=ReviewTask.INVALID, decided_at__date=today).count(),
        } if rev else None),
        "queue_count": Assignment.objects.filter(services.queue_q()).count() if mgr else 0,
        "fix_count": Assignment.objects.filter(fix_by=u, fixed_at__isnull=True).exclude(fix_reason="consensus").count() if rev else 0,
        "cfix_count": Assignment.objects.filter(fix_by=u, fixed_at__isnull=True, fix_reason="consensus").count() if rev else 0,
        "consensus_count": ConsensusItem.objects.filter(status=ConsensusItem.PENDING).count() if mgr else 0,
        "notifs": [[n.text, _ago(n.created_at), n.read] for n in u.notifications.all()[:60]]})
    if mgr:
        accounts = User.objects.filter(role__in=[User.ANNOTATOR, User.REVIEWER], is_superuser=False).order_by("role", "first_name", "username")
        st["accounts"] = [{"id": a.id, "name": NM[a.id], "first_name": a.first_name, "last_name": a.last_name, "username": a.username,
                           "email": a.email, "phone": a.phone, "role": a.role, "active": a.is_active,
                           "projects": a.memberships.count() if a.role == User.ANNOTATOR else a.reviewing_projects.count()} for a in accounts]
        st["reviewers"] = [{"id": a.id, "name": NM[a.id]} for a in accounts if a.role == User.REVIEWER and a.is_active]
    return JsonResponse(st)


@require_GET
@api("admin")
def api_activity(request):
    NM = name_map()
    return JsonResponse({"events": [{"time": timezone.localtime(e.created_at).strftime("%Y-%m-%d %H:%M"), "who": NM.get(e.user_id, "System"),
                                     "action": e.action, "detail": e.detail} for e in AuditLog.objects.all()[:300]]})


# ---------- Administrateur : comptes ----------
@require_POST
@api("admin")
def api_account_create(request):
    d = body(request)
    first, last = (d.get("first_name") or "").strip()[:150], (d.get("last_name") or "").strip()[:150]
    username, email, role, pw = (d.get("username") or "").strip(), (d.get("email") or "").strip(), d.get("role"), d.get("password") or ""
    if not first or not username:
        return err("First name and username are required.")
    if role not in (User.ANNOTATOR, User.REVIEWER):
        return err("Choose a role: annotator or reviewer.")
    try:
        User.username_validator(username)
    except ValidationError:
        return err("The username may only contain letters, digits and @/./+/-/_ .")
    if User.objects.filter(username__iexact=username).exists():
        return err("This username is already taken.")
    bad = _check_email(email) or _pw_error(pw)
    if bad:
        return err(bad)
    u = User.objects.create_user(username=username, password=pw, first_name=first, last_name=last, email=email,
                                 role=role, phone=(d.get("phone") or "").strip()[:30])
    audit(request.user, "account_created", f"{username} ({role})")
    return JsonResponse({"id": u.id})


@require_POST
@api("admin")
def api_account_update(request, pk):
    u = get_object_or_404(User, pk=pk, role__in=[User.ANNOTATOR, User.REVIEWER], is_superuser=False)
    d, what = body(request), []
    if "password" in d:
        bad = _pw_error(d["password"] or "")
        if bad:
            return err(bad)
        u.set_password(d["password"])
        what.append("password reset")
    if "active" in d:
        u.is_active = bool(d["active"])
        what.append("enabled" if u.is_active else "disabled")
    if "first_name" in d:
        email = (d.get("email") or "").strip()
        bad = _check_email(email, u)
        if bad:
            return err(bad)
        if not (d.get("first_name") or "").strip():
            return err("The first name is required.")
        u.first_name, u.last_name = d["first_name"].strip()[:150], (d.get("last_name") or "").strip()[:150]
        u.email, u.phone = email, (d.get("phone") or "").strip()[:30]
        what.append("edited")
    u.save()
    if not u.is_active:
        _drop_sessions(u)
    audit(request.user, "account_updated", f"{u.username}: {', '.join(what)}")
    return JsonResponse({"ok": True})


@require_POST
@api("admin")
def api_account_delete(request, pk):
    account = get_object_or_404(User, pk=pk, is_superuser=False, role__in=[User.ANNOTATOR, User.REVIEWER])
    if request.user.pk == account.pk:
        return err("You cannot delete your own account.")
    name = account.username
    with transaction.atomic():
        # ProjectMember.reviewer uses PROTECT, so remove that association before deletion.
        ProjectMember.objects.filter(reviewer=account).delete()
        account.reviewing_projects.clear()
        _drop_sessions(account)
        account.delete()
    audit(request.user, "account_deleted", f"{name}")
    return JsonResponse({"ok": True})


@require_POST
@api("admin")
def api_platform_reset(request):
    if (body(request).get("confirm") or "") != "RESET":
        return err("Type RESET to confirm the platform reset.")

    admin_ids = set(User.objects.filter(Q(is_superuser=True) | Q(role=User.ADMIN)).values_list("id", flat=True))
    admin_ids.add(request.user.id)

    projects = list(Project.objects.all())
    deleted_project_count = len(projects)
    deleted_account_count = 0

    with transaction.atomic():
        for project in projects:
            for img in project.images.all():
                img.file.delete(save=False)
                for thumb in Path(settings.MEDIA_ROOT, "thumbs").glob(f"{img.id}_*.jpg"):
                    thumb.unlink(missing_ok=True)
            project.delete()

        for account in User.objects.exclude(id__in=admin_ids):
            deleted_account_count += 1
            ProjectMember.objects.filter(reviewer=account).delete()
            account.reviewing_projects.clear()
            _drop_sessions(account)
            account.delete()

        Notification.objects.all().delete()
        AuditLog.objects.all().delete()
        audit(request.user, "platform_reset", f"{deleted_project_count} projects and {deleted_account_count} accounts deleted")

    return JsonResponse({"ok": True, "projects_deleted": deleted_project_count, "accounts_deleted": deleted_account_count})


# ---------- Administrateur : projets ----------
def _clean_label(l):
    return re.sub(r"[<>&\"']", "", str(l)).strip()[:60]


def _golden_from_file(upload):
    """Accepte les formats image courants : CSV filename,label,x,y,width,height
    ou JSON {filename: [{label,x,y,w/h,width/height}]}. Les pixels sont normalisés à l'import."""
    raw, out = _decode(upload.read()), {}
    if upload.name.lower().endswith(".json"):
        for fname, boxes in json.loads(raw).items():
            parsed = []
            for b in boxes:
                if not isinstance(b, dict):
                    continue
                parsed.append({"label": str(b.get("label") or b.get("class") or b.get("category") or ""),
                               "x": float(b.get("x", b.get("left", 0))), "y": float(b.get("y", b.get("top", 0))),
                               "w": float(b.get("w", b.get("width", 0))), "h": float(b.get("h", b.get("height", 0)))})
            if parsed:
                out[os.path.basename(str(fname))] = parsed
        return out

    rows = csv.reader(io.StringIO(raw))
    header = next(rows, [])
    low = [c.strip().lower() for c in header]
    if low:
        def hindex(*names):
            for name in names:
                if name in low:
                    return low.index(name)
            return None
        fi = hindex("filename", "file", "image", "id", "name")
        li = hindex("label", "class", "category", "classe", "annotation")
        xi = hindex("x", "left")
        yi = hindex("y", "top")
        wi = hindex("width", "w")
        hi = hindex("height", "h")
        for row in rows:
            try:
                if fi is None or li is None or xi is None or yi is None or wi is None or hi is None:
                    break
                fname = row[fi].strip()
                if not fname:
                    continue
                out.setdefault(os.path.basename(fname), []).append({
                    "label": row[li].strip(), "x": float(row[xi]), "y": float(row[yi]),
                    "w": float(row[wi]), "h": float(row[hi])})
            except (ValueError, IndexError):
                continue
        if fi is not None:
            return out

    # Ancien format positionnel : fichier,label,x,y,largeur,hauteur.
    for row in csv.reader(io.StringIO(raw)):
        try:
            x, y, w, h = map(float, row[2:6])
        except (ValueError, IndexError):
            continue
        out.setdefault(os.path.basename(row[0].strip()), []).append({"label": row[1].strip(), "x": x, "y": y, "w": w, "h": h})
    return out


def _iter_uploads(uploads):
    """Fichiers image (ou archives .zip) → couples (nom, octets), lus un par un pour limiter la mémoire."""
    for up in uploads:
        if up.name.lower().endswith(".zip"):
            try:
                z = zipfile.ZipFile(up)
            except zipfile.BadZipFile:
                yield up.name, None
                continue
            total = 0
            for info in [i for i in z.infolist() if not i.is_dir()][:MAX_ZIP_ENTRIES]:
                base = os.path.basename(info.filename)
                if base.startswith(".") or "__MACOSX" in info.filename or os.path.splitext(base)[1].lower() not in IMG_EXT:
                    continue
                total += info.file_size
                if info.file_size > MAX_IMG or total > MAX_ZIP_TOTAL:
                    yield base, None
                    continue
                yield base, z.read(info)
        else:
            yield os.path.basename(up.name), (up.read() if up.size <= MAX_IMG else None)


def _normalize(data, fmt, pil):
    """Applique l'orientation EXIF (photos de téléphone) : les boîtes doivent correspondre à l'image réellement affichée."""
    try:
        if pil.getexif().get(0x0112, 1) in (1, None):
            return data
        fixed, buf = ImageOps.exif_transpose(pil), io.BytesIO()
        fixed.save(buf, fmt, **({"quality": 95} if fmt == "JPEG" else {}))
        return buf.getvalue()
    except Exception:
        return data


def ingest(project, uploads, golden_upload):
    if project.data_type == Project.TEXT:
        return ingest_texts(project, uploads, golden_upload)
    if project.data_type == Project.AUDIO:
        return ingest_audio(project, uploads, golden_upload)
    return ingest_images(project, uploads, golden_upload)


# ---------- Textes : import (.txt, .csv, .json, .jsonl) et golden ----------
def _decode(raw):
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("utf-8", "replace")


def _clean_text(t):
    return re.sub(r"\r\n?", "\n", str(t)).replace("\x00", "").strip()


def _normalize_label(label):
    """Clé robuste pour faire correspondre les valeurs du Golden aux classes du projet."""
    import unicodedata
    value = unicodedata.normalize("NFKD", str(label or "")).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "", value.lower())


def _resolve_project_label(value, labels):
    wanted = _normalize_label(value)
    for label in labels:
        if _normalize_label(label) == wanted:
            return label
    return None


def _text_from(obj):
    """(id, texte) d'une entrée JSON : une chaîne, ou un objet {id?, text}."""
    if isinstance(obj, str):
        return None, obj
    if isinstance(obj, dict):
        low = {str(k).lower(): v for k, v in obj.items()}
        txt = next((low[k] for k in TEXT_KEYS if isinstance(low.get(k), str)), None)
        ident = next((str(low[k]) for k in ID_KEYS if low.get(k) not in (None, "")), None)
        return ident, txt
    return None, None


def _iter_texts(uploads, stats):
    """Fichiers de textes → (identifiant, texte). Identifiant par défaut : « fichier#n° de ligne »."""
    for up in uploads:
        fname = os.path.basename(up.name)
        ext = os.path.splitext(fname)[1].lower()
        if ext not in TEXT_EXT or up.size > MAX_TEXT_FILE:
            stats["skipped"] += 1
            continue
        raw = _decode(up.read())
        try:
            if ext == ".txt":
                rows = [(None, line) for line in raw.split("\n")]
            elif ext in (".csv", ".tsv"):
                try:
                    dialect = csv.Sniffer().sniff(raw[:4096], delimiters=",;\t")
                except csv.Error:
                    dialect = csv.excel_tab if ext == ".tsv" else csv.excel
                table = [r for r in csv.reader(io.StringIO(raw), dialect)]
                head = [c.strip().lower() for c in table[0]] if table else []
                ti = next((head.index(k) for k in TEXT_KEYS if k in head), None)
                ii = next((head.index(k) for k in ID_KEYS if k in head), None)
                body_rows = table[1:] if ti is not None else table  # sans en-tête reconnu : 1re colonne = texte
                ti = 0 if ti is None else ti
                rows = [((r[ii].strip() if ii is not None and ii < len(r) else None), r[ti] if ti < len(r) else "") for r in body_rows]
            elif ext == ".jsonl":
                rows = [_text_from(json.loads(l)) for l in raw.split("\n") if l.strip()]
            else:
                data = json.loads(raw)
                if isinstance(data, dict) and not any(k.lower() in TEXT_KEYS for k in data):  # {"id": "texte", …}
                    rows = [(str(k), v) if isinstance(v, str) else (str(k), _text_from(v)[1]) for k, v in data.items()]
                else:
                    rows = [_text_from(x) for x in (data if isinstance(data, list) else [data])]
        except (ValueError, csv.Error):
            stats["skipped"] += 1
            continue
        for n, (ident, txt) in enumerate(rows, 1):
            txt = _clean_text(txt) if isinstance(txt, str) else ""
            if not txt or len(txt) > MAX_TEXT_CHARS:
                if txt:
                    stats["skipped"] += 1
                continue
            yield (ident or f"{fname}#{n}"), txt


def _golden_text_file(upload, default_label):
    """Golden des textes. CSV : id,label,start,end (positions) ou id,label,mot (toutes les occurrences) ; une ligne « id » seule =
    texte sans aucun mot à repérer. JSON : {"id": [{"label","start","end"} | {"label","word"} | "mot"]}."""
    raw, out = _decode(upload.read()), {}
    if upload.name.lower().endswith(".json"):
        for ident, items in json.loads(raw).items():
            out[str(ident)] = [({"label": default_label, "word": i} if isinstance(i, str) else dict(i)) for i in items]
        return out
    for row in csv.reader(io.StringIO(raw)):
        if not row or not row[0].strip() or row[0].strip().lower() in ID_KEYS:
            continue
        ident, spec = row[0].strip(), out.setdefault(row[0].strip(), [])
        label = (row[1].strip() if len(row) > 1 else "") or default_label
        if len(row) > 3 and row[2].strip().isdigit() and row[3].strip().isdigit():
            spec.append({"label": label, "start": int(row[2]), "end": int(row[3])})
        elif len(row) > 2 and row[2].strip():
            spec.append({"label": label, "word": row[2].strip()})
    return out


def _resolve_text_golden(text, spec, labels):
    """Golden → mots repérés {label,start,end}, positions en unités UTF-16 ; classes inconnues et chevauchements écartés."""
    n, found = services.u16len(text), []
    for g in spec:
        label = g.get("label")
        if label not in labels:
            continue
        if "word" in g:
            for m in re.finditer(r"(?<!\w)" + re.escape(str(g["word"])) + r"(?!\w)", text, re.IGNORECASE):
                found.append({"label": label, "start": services.u16len(text[:m.start()]), "end": services.u16len(text[:m.end()])})
        else:
            start, end = int(g["start"]), int(g["end"])
            if 0 <= start < end <= n:
                found.append({"label": label, "start": start, "end": end})
    clean = []
    for b in sorted(found, key=lambda b: (b["start"], -b["end"])):
        if not clean or b["start"] >= clean[-1]["end"]:
            clean.append(b)
    return clean


def _golden_labels_file(upload):
    """Golden de classification, avec colonnes reconnues par leur nom.
    Ex. id,label ; filename,annotation ; id,texte,annotation ; audio_path,label..."""
    raw, out = _decode(upload.read()), {}
    if upload.name.lower().endswith(".json"):
        for ident, lab in json.loads(raw).items():
            out[os.path.basename(str(ident))] = str(lab[0] if isinstance(lab, list) and lab else lab)
        return out

    rows = csv.reader(io.StringIO(raw))
    header = next(rows, [])
    low = [c.strip().lower().replace(" ", "_") for c in header]

    def idx(*names):
        for name in names:
            if name in low:
                return low.index(name)
        return None

    ii = idx("id", "filename", "file", "image", "name", "audio_path", "path", "identifier")
    li = idx("label", "annotation", "class", "category", "classe", "categorie")
    ti = idx("text", "texte", "content", "message", "sentence")
    if ii is not None and li is not None:
        for row in rows:
            try:
                ident = os.path.splitext(os.path.basename(row[ii].strip()))[0]
                value = row[li].strip()
                out[ident] = value
                out[row[ii].strip()] = value
                out[os.path.basename(row[ii].strip())] = value
                if ti is not None and ti < len(row):
                    text = _clean_text(row[ti])
                    if text:
                        out[text] = value
                        out[_normalize_label(text)] = value
            except IndexError:
                continue
        return out

    # Format historique positionnel id,label.
    for row in csv.reader(io.StringIO(raw)):
        if len(row) >= 2 and row[0].strip() and row[0].strip().lower() not in ID_KEYS:
            ident = os.path.splitext(os.path.basename(row[0].strip()))[0]
            out[ident] = row[1].strip()
            out[os.path.basename(row[0].strip())] = row[1].strip()
    return out


def _golden_generic(upload, task):
    """Golden des nouveaux types. Reconnaît les colonnes usuelles des CSV fournis
    (id/filename/audio_path, label/annotation/class, text/texte/transcription) et les JSON existants."""
    raw, out = _decode(upload.read()), {}

    def add_key(ident):
        base = os.path.basename(str(ident).strip())
        stem = os.path.splitext(base)[0]
        keys = {base, stem, str(ident).strip().replace("\\", "/").split("/")[-1]}
        return base, stem, keys

    if upload.name.lower().endswith(".json"):
        for ident, v in json.loads(raw).items():
            base, stem, keys = add_key(ident)
            if task == Project.CLASSIFY:
                items = [{"label": str(v)}]
            elif task == Project.TRANSCRIBE:
                items = [{"text": _clean_text(v if isinstance(v, str) else (v or {}).get("text", ""))}]
            elif task == Project.MULTILABEL:
                items = [{"label": str(l)} for l in (v if isinstance(v, list) else [v])]
            elif task == Project.POLYGON:
                items = [{"label": str(b["label"]), "points": [[float(x), float(y)] for x, y in b["points"]]} for b in v]
            elif task == Project.TIMESTAMP:
                items = [{"label": str(b["label"]), "start": float(b.get("start", b.get("start_time", 0))), "end": float(b.get("end", b.get("end_time", 0)))} for b in v]
            else:
                items = [{"label": str(b["label"]), "x": float(b["x"]), "y": float(b["y"])} for b in v]
            for key in keys:
                out[key] = items
        return out

    rows = csv.reader(io.StringIO(raw))
    header = next(rows, [])
    low = [c.strip().lower().replace(" ", "_") for c in header]

    def idx(*names):
        for name in names:
            if name in low:
                return low.index(name)
        return None

    ii = idx("id", "filename", "file", "image", "name", "audio_path", "path", "identifier")
    pi = idx("audio_path", "path", "filename", "file", "image")
    li = idx("label", "annotation", "class", "category", "classe", "categorie")
    tx = idx("text", "texte", "transcription", "corrected_text", "caption")

    for row in rows:
        if not row:
            continue
        try:
            if ii is not None:
                ident = row[ii].strip()
            elif row:
                ident = row[0].strip()
            else:
                continue
            if not ident:
                continue
            base, stem, keys = add_key(ident)
            if pi is not None and pi < len(row) and row[pi].strip():
                _base, _stem, path_keys = add_key(row[pi].strip())
                keys.update(path_keys)
            if task == Project.CLASSIFY:
                if li is not None and li < len(row) and row[li].strip():
                    for key in keys:
                        out.setdefault(key, [])[:] = [{"label": row[li].strip()}]
            elif task == Project.TRANSCRIBE:
                value = row[tx].strip() if tx is not None and tx < len(row) else (row[1].strip() if len(row) > 1 else "")
                for key in keys:
                    out.setdefault(key, [])[:] = [{"text": _clean_text(value)}]
            elif task == Project.MULTILABEL:
                if li is not None and li < len(row) and row[li].strip():
                    for key in keys:
                        out.setdefault(key, []).append({"label": row[li].strip()})
            elif task == Project.TIMESTAMP:
                si, ei = idx("start", "start_time", "begin", "from"), idx("end", "end_time", "stop", "to")
                if li is not None and si is not None and ei is not None:
                    for key in keys:
                        out.setdefault(key, []).append({"label": row[li].strip(), "start": float(row[si]), "end": float(row[ei])})
            elif task == Project.POLYGON:
                if li is not None and li < len(row):
                    nums = [float(v) for v in re.split(r"[\s;]+", " ".join(row[max(li + 1, 2):]).strip()) if v]
                    if len(nums) >= 6:
                        for key in keys:
                            out.setdefault(key, []).append({"label": row[li].strip(), "points": [[nums[i], nums[i + 1]] for i in range(0, len(nums) - 1, 2)]})
            else:
                if li is not None:
                    xi = idx("x", "left")
                    yi = idx("y", "top")
                    if xi is not None and yi is not None:
                        for key in keys:
                            out.setdefault(key, []).append({"label": row[li].strip(), "x": float(row[xi]), "y": float(row[yi])})
        except (ValueError, IndexError):
            continue

    # Positionnel historique, uniquement si aucune en-tête reconnue n'a été utilisée.
    if not out:
        for row in csv.reader(io.StringIO(raw)):
            if not row or not row[0].strip() or row[0].strip().lower() in ID_KEYS + ("image",):
                continue
            ident = row[0].strip()
            base, stem, keys = add_key(ident)
            try:
                if task == Project.CLASSIFY:
                    for key in keys:
                        out[key] = [{"label": row[1].strip()}]
                elif task == Project.TRANSCRIBE:
                    for key in keys:
                        out[key] = [{"text": _clean_text(",".join(row[1:]))}]
                elif task == Project.MULTILABEL:
                    for key in keys:
                        out.setdefault(key, []).append({"label": row[1].strip()})
                elif task == Project.TIMESTAMP:
                    for key in keys:
                        out.setdefault(key, []).append({"label": row[1].strip(), "start": float(row[2]), "end": float(row[3])})
                elif task == Project.POLYGON:
                    nums = [float(v) for v in re.split(r"[\s;]+", " ".join(row[2:]).strip()) if v]
                    for key in keys:
                        out.setdefault(key, []).append({"label": row[1].strip(), "points": [[nums[i], nums[i + 1]] for i in range(0, len(nums) - 1, 2)]})
                else:
                    for key in keys:
                        out.setdefault(key, []).append({"label": row[1].strip(), "x": float(row[2]), "y": float(row[3])})
            except (ValueError, IndexError):
                continue
    return out


def _fit_golden(task, items, labels, w, h):
    """Golden des nouveaux types → format interne (classes connues, coordonnées normalisées)."""
    if task == Project.TRANSCRIBE:
        return items[:1] or [{"text": ""}]
    if task == Project.MULTILABEL:
        got = {b["label"] for b in items}
        return [{"label": l} for l in labels if l in got]
    clean = []
    for b in items:
        if b.get("label") not in labels:
            continue
        if task == Project.POLYGON:
            pts = b["points"]
            if len(pts) < 3:
                continue
            if w and h and any(max(x, y) > 1 for x, y in pts):
                pts = [[x / w, y / h] for x, y in pts]
            clean.append({"label": b["label"], "points": [[min(max(x, 0), 1), min(max(y, 0), 1)] for x, y in pts]})
        else:
            x, y = b["x"], b["y"]
            if w and h and max(x, y) > 1:
                x, y = x / w, y / h
            clean.append({"label": b["label"], "x": min(max(x, 0), 1), "y": min(max(y, 0), 1)})
    return clean


NEW_TASKS = (Project.POLYGON, Project.KEYPOINT, Project.MULTILABEL, Project.TRANSCRIBE)


def ingest_texts(project, uploads, golden_upload):
    labels, stats = project.label_list, Counter()
    if project.task in NEW_TASKS:
        gen = _golden_generic(golden_upload, project.task) if golden_upload else {}
        seen = set(project.images.exclude(sha1="").values_list("sha1", flat=True))
        for ident, txt in _iter_texts(uploads, stats):
            sha = hashlib.sha1(txt.encode("utf-8")).hexdigest()
            if sha in seen:
                stats["duplicates"] += 1
                continue
            img = Image(project=project, original_name=ident[:255], sha1=sha, text=txt)
            if ident in gen:
                img.is_golden, img.golden_boxes = True, _fit_golden(project.task, gen[ident], labels, 0, 0)
                stats["golden"] += 1
            img.save()
            seen.add(sha)
            stats["added"] += 1
        return stats
    if project.task == Project.CLASSIFY:
        glab = _golden_labels_file(golden_upload) if golden_upload else {}
        seen = set(project.images.exclude(sha1="").values_list("sha1", flat=True))
        for ident, txt in _iter_texts(uploads, stats):
            sha = hashlib.sha1(txt.encode("utf-8")).hexdigest()
            if sha in seen:
                stats["duplicates"] += 1
                continue
            img = Image(project=project, original_name=ident[:255], sha1=sha, text=txt)
            golden_value = glab.get(ident) or glab.get(txt) or glab.get(_normalize_label(txt))
            resolved_label = _resolve_project_label(golden_value, labels)
            if resolved_label:
                img.is_golden, img.golden_boxes = True, [{"label": resolved_label}]
                stats["golden"] += 1
            img.save()
            seen.add(sha)
            stats["added"] += 1
        return stats
    golden = _golden_text_file(golden_upload, labels[0] if labels else "") if golden_upload else {}
    seen = set(project.images.exclude(sha1="").values_list("sha1", flat=True))
    for ident, txt in _iter_texts(uploads, stats):
        sha = hashlib.sha1(txt.encode("utf-8")).hexdigest()
        if sha in seen:
            stats["duplicates"] += 1
            continue
        img = Image(project=project, original_name=ident[:255], sha1=sha, text=txt)
        if ident in golden:
            img.is_golden, img.golden_boxes = True, _resolve_text_golden(txt, golden[ident], labels)
            stats["golden"] += 1
        img.save()
        seen.add(sha)
        stats["added"] += 1
    return stats


def ingest_audio(project, uploads, golden_upload):
    """Importe de vrais conteneurs audio vérifiés, avec durée et golden facultatif."""
    stats = Counter()
    labels = project.label_list
    golden = _golden_generic(golden_upload, project.task) if golden_upload else {}
    seen = set(project.images.exclude(sha1="").values_list("sha1", flat=True))

    def files():
        for up in uploads:
            if up.name.lower().endswith(".zip"):
                try:
                    z = zipfile.ZipFile(up)
                except zipfile.BadZipFile:
                    stats["skipped"] += 1
                    continue
                total = 0
                for info in z.infolist():
                    name = os.path.basename(info.filename)
                    ext = os.path.splitext(name)[1].lower()
                    if info.is_dir() or name.startswith(".") or ext not in AUDIO_EXT:
                        continue
                    total += info.file_size
                    if info.file_size > settings.MAX_AUDIO_UPLOAD_SIZE or total > MAX_ZIP_TOTAL:
                        stats["skipped"] += 1
                        continue
                    yield name, z.read(info)
            else:
                yield os.path.basename(up.name), up.read() if up.size <= settings.MAX_AUDIO_UPLOAD_SIZE else None

    for name, data in files():
        ext = os.path.splitext(name)[1].lower()
        if data is None or ext not in AUDIO_EXT:
            stats["skipped"] += 1
            continue
        try:
            content_type, duration = audio.probe(data, name)
        except ValueError:
            stats["skipped"] += 1
            continue
        sha = hashlib.sha1(data).hexdigest()
        if sha in seen:
            stats["duplicates"] += 1
            continue
        img = Image(project=project, original_name=name[:255], sha1=sha)
        img.file.save(name, ContentFile(data), save=False)
        ident = os.path.splitext(name)[0]
        items = golden.get(name) or golden.get(ident) or []
        if project.task == Project.CLASSIFY:
            label = items[0].get("label") if items and isinstance(items[0], dict) else ""
            if label in labels:
                img.is_golden, img.golden_boxes = True, [{"label": label}]
                stats["golden"] += 1
        elif project.task == Project.MULTILABEL:
            got = {b.get("label") for b in items if isinstance(b, dict)}
            if name in golden or ident in golden:
                img.is_golden, img.golden_boxes = True, [{"label": l} for l in labels if l in got]
                stats["golden"] += 1
        elif project.task == Project.TRANSCRIBE:
            if name in golden or ident in golden:
                text = items[0].get("text", "") if items and isinstance(items[0], dict) else ""
                img.is_golden, img.golden_boxes = True, [{"text": _clean_text(text)[:MAX_TEXT_CHARS]}]
                stats["golden"] += 1
        elif project.task == Project.TIMESTAMP:
            if name in golden or ident in golden:  # balises temporelles de référence : classes connues, 0 ≤ début < fin ≤ durée
                segs = []
                for b in items:
                    try:
                        start, end = round(float(b["start"]), 3), round(min(float(b["end"]), duration), 3)
                    except (KeyError, TypeError, ValueError):
                        continue
                    if b.get("label") in labels and 0 <= start < end:
                        segs.append({"label": b["label"], "start": start, "end": end})
                img.is_golden, img.golden_boxes = True, sorted(segs, key=lambda b: (b["start"], b["end"]))
                stats["golden"] += 1
        img.save()
        AudioFile.objects.create(image=img, duration=duration, content_type=content_type, size=len(data))
        seen.add(sha)
        stats["added"] += 1
    return stats


def ingest_images(project, uploads, golden_upload):
    labels, stats = project.label_list, Counter()
    classify, generic = project.task == Project.CLASSIFY, project.task in NEW_TASKS
    golden = ((_golden_generic(golden_upload, project.task) if generic else _golden_labels_file(golden_upload) if classify
               else _golden_from_file(golden_upload)) if golden_upload else {})
    seen = set(project.images.exclude(sha1="").values_list("sha1", flat=True))
    for name, data in _iter_uploads(uploads):
        if data is None or os.path.splitext(name)[1].lower() not in IMG_EXT and not name.lower().endswith(".zip"):
            stats["skipped"] += 1
            continue
        sha = hashlib.sha1(data).hexdigest()
        if sha in seen:
            stats["duplicates"] += 1
            continue
        try:
            pil = PILImage.open(io.BytesIO(data))
            fmt = pil.format
            pil.verify()
            pil = PILImage.open(io.BytesIO(data))
        except Exception:
            stats["skipped"] += 1
            continue
        if fmt not in IMG_FORMATS:
            stats["skipped"] += 1
            continue
        data = _normalize(data, fmt, pil)
        try:
            with PILImage.open(io.BytesIO(data)) as normalized:
                width, height = normalized.width, normalized.height
        except Exception:
            width, height = pil.width, pil.height
        img = Image(project=project, original_name=name[:255], sha1=sha, width=width, height=height)
        services.attach_file(img, name, ContentFile(data))
        boxes = golden.get(name)
        if generic:
            if boxes is not None:
                img.is_golden, img.golden_boxes = True, _fit_golden(project.task, boxes, labels, img.width, img.height)
                stats["golden"] += 1
            boxes = None
        if classify:
            if boxes in labels:
                img.is_golden, img.golden_boxes = True, [{"label": boxes}]
                stats["golden"] += 1
            boxes = None
        if boxes is not None:
            px = any(max(b["x"], b["y"], b["w"], b["h"]) > 1 for b in boxes)
            clean = []
            for b in boxes:
                if b["label"] not in labels:
                    continue
                if px and img.width and img.height:
                    b = {**b, "x": b["x"] / img.width, "w": b["w"] / img.width, "y": b["y"] / img.height, "h": b["h"] / img.height}
                x, y = min(max(b["x"], 0), 1), min(max(b["y"], 0), 1)
                clean.append({"label": b["label"], "x": x, "y": y, "w": min(b["w"], 1 - x), "h": min(b["h"], 1 - y)})
            img.is_golden, img.golden_boxes = True, clean
            stats["golden"] += 1
        img.save()
        seen.add(sha)
        stats["added"] += 1
    return stats


def _ingest_message(s):
    msg = f"{s['added']} item(s) added ({s['golden']} golden)"
    extra = [f"{s[k]} {t}" for k, t in (("duplicates", "duplicate(s) ignored"), ("skipped", "invalid file(s) or text(s) ignored")) if s[k]]
    return msg + (" · " + ", ".join(extra) if extra else "")


def _targets(f):
    """Objectifs du projet : volume cible (mode suivi), data par jour et par annotateur, heures par jour."""
    out = {}
    for k, cast, hi in (("target_items", int, 10_000_000), ("daily_target", int, 100_000), ("daily_hours", float, 24)):
        v = f.get(k)
        if v in (None, ""):
            continue
        try:
            v = cast(float(v)) if cast is int else round(float(v), 2)
        except (TypeError, ValueError):
            return {}, "Targets must be numbers."
        if not 0 <= v <= hi:
            return {}, "A target is out of range."
        out[k] = v
    return out, None


def _consensus_params(f, n_annotators=None, mode=Project.ANNOTATE):
    """Réglages du consensus (création du projet ou Settings). Retourne ({champs}, erreur)."""
    if f.get("consensus") is None:
        return {}, None
    on = str(f.get("consensus")).lower() in ("1", "true", "on", "yes") and mode != Project.TRACK
    out = {"consensus": on}
    if not on:
        return out, None
    spec = (("consensus_annotators", 2, consensus.MAX_PARTICIPANTS, 3, "Annotators per item"), ("consensus_percent", 1, 100, 100, "Share of items"),
            ("consensus_threshold", 1, 100, 50, "Similarity threshold"), ("consensus_min", 1, 100, 66, "Minimum consensus"))
    for key, lo, hi, default, nice in spec:
        raw = f.get(key)
        try:
            v = int(float(raw)) if raw not in (None, "") else default
        except (TypeError, ValueError):
            return {}, f"{nice} must be a number."
        if not lo <= v <= hi:
            return {}, f"{nice} must be between {lo} and {hi}."
        out[key] = v
    if n_annotators is not None and n_annotators < out["consensus_annotators"]:
        if n_annotators < 2:
            return {}, "Consensus needs at least 2 annotators in the project."
        return {}, f"Select at least {out['consensus_annotators']} annotators for a consensus of {out['consensus_annotators']} annotators per item."
    return out, None


def _dates(f):
    return parse_date(f.get("start") or ""), parse_date(f.get("end") or "")


@require_POST
@api("admin")
def api_project_create(request):
    f = request.POST
    name = (f.get("name") or "").strip()[:120]
    try:
        labels = list(dict.fromkeys(_clean_label(l) for l in json.loads(f.get("labels") or "[]")))
    except (ValueError, TypeError):
        labels = []
    labels = [l for l in labels if l]
    ids = lambda xs: [int(x) for x in xs if str(x).isdigit()]
    try:
        assign = {int(k): int(v) for k, v in json.loads(f.get("assign") or "{}").items() if str(v).isdigit()}
    except (ValueError, AttributeError):
        assign = {}
    annotators = list(User.objects.filter(pk__in=ids(f.getlist("annotators")), role=User.ANNOTATOR, is_active=True))
    reviewers = {r.id: r for r in User.objects.filter(pk__in=ids(f.getlist("reviewers")) + list(assign.values()),
                                                      role=User.REVIEWER, is_active=True)}
    try:
        every = max(0, int(f.get("review_every") if f.get("review_every") not in (None, "") else 6))
    except ValueError:
        every = 6
    data_type = f.get("data_type") or Project.IMAGE
    if data_type not in dict(Project.DATA_TYPES): return err("Unknown data type.")
    task = f.get("task") or Project.DETECT
    if task not in Project.TASKS_BY_TYPE.get(data_type, (Project.DETECT,)): task = Project.DETECT
    mode = f.get("mode") if f.get("mode") in dict(Project.MODES) else Project.ANNOTATE
    if mode == Project.TRACK:
        return err("Tracking-only projects are not available.")
    targets, bad = _targets(f)
    if bad: return err(bad)
    cons, bad = _consensus_params(f, len(annotators), mode)
    if bad: return err(bad)
    if not name: return err("Please enter a project name.")
    if mode == Project.TRACK and not targets.get("target_items"): return err("Enter the target volume of the project (items to annotate in the external tool).")
    if not labels and task != Project.TRANSCRIBE and mode != Project.TRACK: return err("Add at least one label." if task == Project.CLASSIFY else "Add at least one class to annotate." if data_type != Project.TEXT else "Add at least one category of words to flag.")
    if not annotators: return err("Select at least one annotator.")
    if not reviewers: return err("Select at least one reviewer.")
    start, end = _dates(f)
    with transaction.atomic():
        p = Project.objects.create(name=name, data_type=data_type, task=task, client=(f.get("client") or "").strip()[:120], created_by=request.user, start_date=start,
                                   end_date=end, labels="\n".join(labels), review_every=every, instructions=(f.get("instructions") or "").strip()[:5000],
                                   mode=mode, **targets, **cons)
        p.reviewers.set(reviewers.values())
        # choix explicites d'abord, puis affectation équilibrée des autres annotateurs
        for a in sorted(annotators, key=lambda a: assign.get(a.id) not in reviewers):
            ProjectMember.objects.create(project=p, annotator=a, reviewer=reviewers.get(assign.get(a.id)) or services.pick_reviewer(p))
        for r in p.reviewers.all():
            services.notify([r], f"You are reviewer of {p.name}: {p.members.filter(reviewer=r).count()} annotator(s) to supervise.")
    audit(request.user, "project_created", p.name)
    return JsonResponse({"id": p.id, "message": f"Project created with {len(annotators)} annotator(s) and {len(reviewers)} reviewer(s)."})


@require_POST
@api("admin")
def api_images(request, pid):
    """Import d'images par lots (fichiers ou archives .zip), avec un golden facultatif ; sans répartition."""
    p = get_object_or_404(Project, pk=pid)
    try:
        s = ingest(p, request.FILES.getlist("images"), request.FILES.get("golden"))
    except (ValueError, KeyError, TypeError, AttributeError, UnicodeDecodeError):
        return err("The Golden Standard file is not valid (see the format in the README).")
    audit(request.user, "images_imported", f"{p.name}: {_ingest_message(s)}")
    return JsonResponse({"stats": dict(s), "message": _ingest_message(s), "unassigned": p.images.filter(assignment__isnull=True).count()})


@require_POST
@api("admin")
def api_distribute(request, pid):
    p = get_object_or_404(Project, pk=pid)
    if not p.members.exists():
        return err("This project has no annotator yet.")
    n = services.distribute(p)
    for m in p.members.select_related("annotator"):
        got = Assignment.objects.filter(annotator=m.annotator, image__project=p, annotated_at__isnull=True).count()
        if n and got:
            services.notify([m.annotator], f"New images in {p.name}: {got} to annotate.")
    audit(request.user, "images_distributed", f"{p.name}: {n} image(s)")
    return JsonResponse({"distributed": n, "message": f"{n} image(s) shared equally between {p.members.count()} annotator(s)."})


@require_POST
@api("admin")
def api_project_settings(request, pid):
    p, d = get_object_or_404(Project, pk=pid), body(request)
    if "name" in d:
        name = (d["name"] or "").strip()[:120]
        if not name:
            return err("The project name is required.")
        p.name = name
    for k in ("client",):
        if k in d:
            setattr(p, k, (d[k] or "").strip()[:120])
    if "instructions" in d:
        p.instructions = (d["instructions"] or "").strip()[:5000]
    if "start" in d or "end" in d:
        p.start_date, p.end_date = _dates({"start": d.get("start"), "end": d.get("end")})
    if "review_every" in d:
        try:
            p.review_every = max(0, int(d["review_every"]))
        except (TypeError, ValueError):
            return err("Review frequency must be a number.")
    targets, bad = _targets(d)
    if bad:
        return err(bad)
    for k, v in targets.items():
        setattr(p, k, v)
    cons, bad = _consensus_params(d, p.members.count(), p.mode)
    if bad:
        return err(bad)
    for k, v in cons.items():
        setattr(p, k, v)
    if d.get("add_labels"):
        new = [_clean_label(l) for l in d["add_labels"]]
        p.labels = "\n".join(dict.fromkeys(p.label_list + [l for l in new if l]))
    if "state" in d:
        if d["state"] not in dict(Project.STATES):
            return err("Unknown state.")
        p.state = d["state"]
    p.save()
    if cons.get("consensus"):
        consensus.ensure_items(p)  # les data pas encore annotées entrent en consensus
    audit(request.user, "project_settings", f"{p.name}: {', '.join(k for k in d)}")
    return JsonResponse({"ok": True})


@require_POST
@api("admin")
def api_project_delete(request, pid):
    p = get_object_or_404(Project, pk=pid)
    if (body(request).get("confirm") or "") != p.name:
        return err("Type the exact project name to confirm.")
    for img in p.images.all():
        img.file.delete(save=False)
        for t in Path(settings.MEDIA_ROOT, "thumbs").glob(f"{img.id}_*.jpg"):
            t.unlink(missing_ok=True)
    name = p.name
    p.delete()
    audit(request.user, "project_deleted", name)
    return JsonResponse({"ok": True})


@require_POST
@api("admin")
def api_team(request, pid):
    """Modifier l'équipe d'un projet : ajouter/retirer annotateurs et reviewers, changer le reviewer d'un annotateur."""
    p, d = get_object_or_404(Project, pk=pid), body(request)
    op, ids = d.get("op"), [int(x) for x in d.get("ids", []) if str(x).isdigit()]
    if op == "add_reviewers":
        p.reviewers.add(*User.objects.filter(pk__in=ids, role=User.REVIEWER, is_active=True))
    elif op == "add_annotators":
        chosen = User.objects.filter(pk=d.get("reviewer"), role=User.REVIEWER, is_active=True).first()
        if chosen:
            p.reviewers.add(chosen)
        if not p.reviewers.exists():
            return err("Add a reviewer to the project first.")
        new = [u for u in User.objects.filter(pk__in=ids, role=User.ANNOTATOR, is_active=True)
               if not ProjectMember.objects.filter(project=p, annotator=u).exists()]
        for u in new:
            ProjectMember.objects.create(project=p, annotator=u, reviewer=chosen or services.pick_reviewer(p))
        services.distribute(p, rebalance=True)  # les images non encore annotées sont re-réparties équitablement
        for u in new:
            services.notify([u], f"You were added to {p.name}: {u.assignments.filter(image__project=p).count()} images assigned.")
    elif op == "set_reviewer":
        m = get_object_or_404(ProjectMember, project=p, annotator_id=d.get("annotator"))
        r = get_object_or_404(User, pk=d.get("reviewer"), role=User.REVIEWER, is_active=True)
        p.reviewers.add(r)
        m.reviewer = r
        m.save()
        ReviewTask.objects.filter(assignment__annotator_id=m.annotator_id, assignment__image__project=p,
                                  verdict=ReviewTask.PENDING).update(reviewer=r)
    elif op == "remove_annotator":
        m = get_object_or_404(ProjectMember, project=p, annotator_id=d.get("annotator"))
        mine = Assignment.objects.filter(annotator_id=m.annotator_id, image__project=p)
        if mine.filter(annotated_at__isnull=False).exists():
            return err("This annotator already has annotated images in the project. Reject the annotator from Points instead.")
        mine.filter(fix_by__isnull=True).delete()
        m.delete()
        services.distribute(p, rebalance=True)
    elif op == "remove_reviewer":
        rid = d.get("reviewer")
        if p.members.filter(reviewer_id=rid).exists():
            return err("Move this reviewer's annotators to another reviewer first.")
        p.reviewers.remove(rid)
    else:
        return err("Unknown operation.")
    audit(request.user, "team_changed", f"{p.name}: {op}")
    return JsonResponse({"ok": True})


@require_POST
@api("admin")
def api_decision(request, pk):
    d = body(request).get("decision")
    if d not in ("valid", "rejected", "pending"):
        return err("Unknown decision.")
    u = User.objects.filter(pk=pk, role=User.ANNOTATOR).first()
    if u:
        u.decision = d
        u.save(update_fields=["decision"])
        audit(request.user, "annotator_decision", f"{u.username}: {d}")
    return JsonResponse({"ok": True})


# ---------- Administrateur : données annotées, export ----------
@require_GET
@api("admin")
def api_data(request, pid):
    """Navigateur de données : toutes les images d'un projet avec leur statut, filtrables, paginées."""
    p, NM = get_object_or_404(Project, pk=pid), name_map()
    status, q = request.GET.get("status", ""), (request.GET.get("q") or "").lower()
    try:
        page, size = max(1, int(request.GET.get("page", 1))), min(max(int(request.GET.get("size", 24)), 1), 100)
    except ValueError:
        page, size = 1, 24
    members = {m.annotator_id: m for m in p.members.select_related("reviewer")}
    assigns = {a.image_id: a for a in Assignment.objects.filter(image__project=p, consensus_extra=False).select_related("annotator", "consensus").prefetch_related("reviews")}
    counts, rows = Counter(), []
    for img in p.images.all():
        a = assigns.get(img.id)
        st = services.image_status(a)
        counts[st] += 1
        counts["golden"] += img.is_golden
        counts["all"] += 1
        if (status == "golden" and not img.is_golden) or (status not in ("", "golden") and status != st):
            continue
        if q and q not in img.original_name.lower():
            continue
        last = max(a.reviews.all(), key=lambda t: t.attempt, default=None) if a else None
        rows.append({"image_id": img.id, "aid": a.id if a else None, "name": img.original_name, "kind": p.data_type, "task": p.task, "text": img.text[:6000],
                     "duration": audio_duration(img), "consensus": (a.consensus.score if a and a.consensus_id and a.consensus.status != ConsensusItem.COLLECTING else None),
                     "url": img_url(img) if img.file else "", "turl": thumb_url(img) if img.file else "", "w": img.width, "h": img.height,
                     "skips": a.skip_count if a else 0, "fix_by": NM[a.fix_by_id] if a and a.fix_by_id else "",
                     "status": st, "golden": img.is_golden, "golden_boxes": img.golden_boxes if img.is_golden else None,
                     "annotator": NM[a.annotator_id] if a else "", "reviewer": NM[a.fix_by_id] if a and a.fix_by_id and not a.fixed_at else (NM[members[a.annotator_id].reviewer_id] if a and a.annotator_id in members else ""),
                     "boxes": a.boxes if a and a.annotated_at else [], "attempts": a.attempts if a else 0,
                     "comment": (a.rework_comment if a and a.rework else (last.comment if last else ""))})
    pages = max(1, -(-len(rows) // size))
    return JsonResponse({"total": len(rows), "page": min(page, pages), "pages": pages, "counts": dict(counts),
                         "items": rows[(min(page, pages) - 1) * size: min(page, pages) * size], "labels": p.label_list})


@require_POST
@api("admin")
def api_reopen(request, pk):
    a = get_object_or_404(Assignment, pk=pk, annotated_at__isnull=False)
    comment = (body(request).get("comment") or "").strip()[:500]
    if not comment:
        return err("Please explain what must be corrected.")
    services.reopen(a, comment)
    audit(request.user, "image_reopened", f"{services.item_code(a.image)} ({a.image.project.name})")
    return JsonResponse({"ok": True})


@require_GET
@api("admin")
def api_export_preview(request, pid):
    p = get_object_or_404(Project, pk=pid)
    _, summary = exports.collect(p, exports.parse_params(request.GET, p.data_type, p.task))
    return JsonResponse(summary)


@require_GET
@api("admin")
def api_export(request, pid):
    p = get_object_or_404(Project, pk=pid)
    params = exports.parse_params(request.GET, p.data_type, p.task)
    content, fname, mime = exports.build(p, params)
    audit(request.user, "dataset_exported", f"{p.name}: {params['fmt']}")
    resp = FileResponse(content, content_type=mime) if hasattr(content, "read") else HttpResponse(content, content_type=mime)
    resp["Content-Disposition"] = f'attachment; filename="{fname}"'
    return resp


# ---------- Annotateur ----------
def _item(a, readonly=False):
    """Une data à annoter : image (url, taille) ou texte (text). `boxes` = boîtes (image) ou mots repérés (texte)."""
    img = a.image
    d = {"id": a.id, "kind": img.project.data_type, "task": img.project.task, "labels": img.project.label_list, "code": services.item_code(img), "rework": a.rework, "readonly": readonly,
         "comment": a.rework_comment if a.rework else "", "skipped": a.skipped and not a.annotated_at,
         "boxes": a.boxes if (a.rework or readonly) else []}
    if img.project.data_type == Project.TEXT:
        d.update(text=img.text, url="", w=0, h=0)
    elif img.project.data_type == Project.AUDIO:
        meta = getattr(img, "audio", None)
        d.update(text="", url=img_url(img), w=0, h=0,
                 duration=float(meta.duration) if meta else 0,
                 content_type=meta.content_type if meta else "")
    else:
        d.update(url=img_url(img), w=img.width, h=img.height)
    return d


def _mine(user, p):
    return Assignment.objects.filter(annotator=user, image__project=p, fix_by__isnull=True).select_related("image", "image__project")


def _clean_annotations(image, raw):
    """Valide ce que renvoie l'éditeur : boîtes (image) ou mots repérés (texte). Lève ValueError(message)."""
    if not isinstance(raw, list):
        raise ValueError("Invalid annotation.")
    labels, out, task = image.project.label_list, [], image.project.task
    if task == Project.MULTILABEL:  # zéro, un ou plusieurs labels pour toute la data
        got = [b.get("label") for b in raw if isinstance(b, dict)]
        if len(got) != len(raw) or any(l not in labels for l in got):
            raise ValueError("Invalid label.")
        return [{"label": l} for l in labels if l in got]
    if task == Project.TRANSCRIBE:  # texte libre (transcription, description, traduction…)
        txt = raw[0].get("text") if raw and isinstance(raw[0], dict) else ""
        txt = _clean_text(txt if isinstance(txt, str) else "")[:MAX_TEXT_CHARS]
        lab = raw[0].get("label") if raw and isinstance(raw[0], dict) else None
        return [{"text": txt, **({"label": lab} if lab in labels else {})}]
    if task == Project.TIMESTAMP:  # balises temporelles : {label, start, end} en secondes, dans la durée de l'enregistrement
        duration = audio_duration(image)
        for b in raw:
            try:
                start, end = round(float(b["start"]), 3), round(float(b["end"]), 3)
            except (KeyError, TypeError, ValueError, AttributeError):
                raise ValueError("Invalid time range.")
            if b.get("label") not in labels or start < 0 or end - start < 0.01 or end > duration + 0.05:
                raise ValueError("Each timestamp needs a class and a time range inside the recording.")
            out.append({"label": b["label"], "start": start, "end": min(end, round(duration, 3))})
        out.sort(key=lambda b: (b["start"], b["end"]))
        return out
    if task == Project.POLYGON:
        for b in raw:
            try:
                pts = [[min(max(float(x), 0), 1), min(max(float(y), 0), 1)] for x, y in b["points"]]
            except (KeyError, TypeError, ValueError):
                raise ValueError("Invalid polygon.")
            if b.get("label") not in labels or not 3 <= len(pts) <= 500:
                raise ValueError("A polygon needs a class and at least 3 points.")
            area = abs(sum(pts[i][0] * pts[i - 1][1] - pts[i - 1][0] * pts[i][1] for i in range(len(pts)))) / 2
            if area < 1e-5:
                raise ValueError("A polygon is too small.")
            out.append({"label": b["label"], "points": [[round(x, 5), round(y, 5)] for x, y in pts]})
        return out
    if task == Project.KEYPOINT:
        for b in raw:
            try:
                x, y = min(max(float(b["x"]), 0), 1), min(max(float(b["y"]), 0), 1)
            except (KeyError, TypeError, ValueError):
                raise ValueError("Invalid point.")
            if b.get("label") not in labels:
                raise ValueError("Invalid point.")
            out.append({"label": b["label"], "x": round(x, 5), "y": round(y, 5)})
        return out
    if task == Project.CLASSIFY:  # un seul label pour toute la data
        if len(raw) != 1 or not isinstance(raw[0], dict) or raw[0].get("label") not in labels:
            raise ValueError("Choose exactly one label for this item.")
        return [{"label": raw[0]["label"]}]
    if image.project.data_type == Project.TEXT:
        n = services.u16len(image.text)
        for b in raw:
            try:
                start, end = int(b["start"]), int(b["end"])
            except (KeyError, TypeError, ValueError):
                raise ValueError("Invalid selection.")
            if b.get("label") not in labels or not 0 <= start < end <= n:
                raise ValueError("Invalid selection.")
            out.append({"label": b["label"], "start": start, "end": end})
        out.sort(key=lambda b: b["start"])
        if any(y["start"] < x["end"] for x, y in zip(out, out[1:])):
            raise ValueError("Two highlighted words overlap.")
        return out
    for b in raw:
        try:
            x, y, w, h = (min(max(float(b[k]), 0), 1) for k in "xywh")
        except (KeyError, TypeError, ValueError):
            raise ValueError("Invalid box.")
        if b.get("label") not in labels or w < 0.003 or h < 0.003:
            raise ValueError("Invalid box.")
        out.append({"label": b["label"], "x": x, "y": y, "w": min(w, 1 - x), "h": min(h, 1 - y)})
    return out


def _seconds(d):
    try:
        return min(max(int(d.get("seconds") or 0), 0), 3600)
    except (TypeError, ValueError):
        return 0


# ---------- Audio : transcription, segments et diarisation ----------
def _audio_assignment(request, pk, edit=False):
    """Retourne une affectation audio visible/modifiable par l'utilisateur courant."""
    a = get_object_or_404(Assignment.objects.select_related("image", "image__project", "image__audio"), pk=pk,
                          image__project__data_type=Project.AUDIO)
    u = request.user
    reviewer = ReviewTask.objects.filter(assignment=a, reviewer=u).exists()
    can_see = u.is_manager or a.annotator_id == u.id or a.fix_by_id == u.id or reviewer
    if not can_see:
        raise Http404
    if edit and not (u.is_manager or a.annotator_id == u.id or a.fix_by_id == u.id):
        return None
    return a


def _audio_payload(a):
    asset = a.image.audio
    transcription = getattr(asset, "transcription", None)
    speakers = list(asset.speakers.values("id", "name"))
    segments = []
    if transcription:
        segments = [{"id": s.id, "order": s.order, "start": float(s.start), "end": float(s.end), "text": s.text,
                     "speaker_id": s.speaker_id, "validated": s.validated} for s in transcription.segments.select_related("speaker")]
    jobs = [{"id": j.id, "kind": j.kind, "status": j.status, "error": j.error, "language": j.language}
            for j in asset.jobs.all()[:10]]
    return {"id": a.id, "code": services.item_code(a.image), "url": img_url(a.image), "duration": float(asset.duration),
            "content_type": asset.content_type, "transcription": ({"raw_text": transcription.raw_text,
            "corrected_text": transcription.corrected_text, "language": transcription.language,
            "detected_language": transcription.detected_language, "status": transcription.status, "error": transcription.error} if transcription else None),
            "segments": segments, "speakers": speakers, "jobs": jobs}


@require_GET
@api()
def api_audio_detail(request, pk):
    return JsonResponse(_audio_payload(_audio_assignment(request, pk)))


@require_POST
@api()
def api_audio_job(request, pk, kind):
    a = _audio_assignment(request, pk, edit=True)
    if not a:
        return err("Only the assigned annotator, fixer or administrator can start audio processing.", 403)
    if a.image.project.state != "active":
        return err("This project is paused.", 403)
    d = body(request)
    try:
        job, created = audio.enqueue(a.image.audio, kind, request.user, (d.get("language") or "").strip())
    except ValueError as exc:
        return err(str(exc))
    audit(request.user, f"audio_{kind}_queued", f"{services.item_code(a.image)} ({a.image.project.name})")
    return JsonResponse({"id": job.id, "status": job.status, "queued": created})


def _clean_audio_segments(raw, duration, speaker_ids):
    if not isinstance(raw, list) or len(raw) > 5000:
        raise ValueError("Invalid audio segments.")
    out, previous = [], 0.0
    for order, value in enumerate(raw):
        if not isinstance(value, dict):
            raise ValueError("Invalid audio segment.")
        try:
            start, end = round(float(value.get("start")), 3), round(float(value.get("end")), 3)
        except (TypeError, ValueError):
            raise ValueError("Segment times must be numbers.")
        if not 0 <= start < end <= duration + .001 or start < previous:
            raise ValueError("Segments must be ordered and within the audio duration.")
        sid = value.get("speaker_id")
        if sid not in (None, ""):
            try: sid = int(sid)
            except (TypeError, ValueError): raise ValueError("Unknown speaker.")
            if sid not in speaker_ids: raise ValueError("Unknown speaker.")
        else:
            sid = None
        out.append({"order": order, "start": start, "end": end, "text": _clean_text(value.get("text") or "")[:20000],
                    "speaker_id": sid, "validated": bool(value.get("validated"))})
        previous = start
    return out


@require_POST
@api()
def api_audio_save(request, pk):
    a = _audio_assignment(request, pk, edit=True)
    if not a:
        return err("Only the assigned annotator, fixer or administrator can edit this audio.", 403)
    d, asset = body(request), a.image.audio
    transcription, _ = AudioTranscription.objects.get_or_create(audio=asset)
    corrected = d.get("corrected_text")
    if corrected is not None:
        if not isinstance(corrected, str) or len(corrected) > 200000:
            return err("The corrected transcript is invalid.")
        transcription.corrected_text = _clean_text(corrected)
    if d.get("language") is not None:
        transcription.language = str(d.get("language") or "")[:16]
    with transaction.atomic():
        if "segments" in d:
            try:
                values = _clean_audio_segments(d["segments"], float(asset.duration), set(asset.speakers.values_list("id", flat=True)))
            except ValueError as exc:
                return err(str(exc))
            transcription.segments.all().delete()
            AudioSegment.objects.bulk_create([AudioSegment(transcription=transcription, updated_by=request.user, **v) for v in values])
        transcription.status, transcription.error = AudioTranscription.READY, ""
        transcription.save()
    audit(request.user, "audio_saved", f"{services.item_code(a.image)} ({a.image.project.name})")
    return JsonResponse({"ok": True, **_audio_payload(a)})


@require_POST
@api()
def api_audio_speaker(request, pk):
    a = _audio_assignment(request, pk, edit=True)
    if not a:
        return err("Only the assigned annotator, fixer or administrator can edit speakers.", 403)
    d = body(request)
    speaker_id = d.get("speaker_id")
    name = _clean_text(d.get("name") or "")[:80]
    if not name:
        return err("A speaker name is required.")
    if speaker_id:
        try:
            speaker = AudioSpeaker.objects.get(audio=a.image.audio, pk=int(speaker_id))
        except (TypeError, ValueError, AudioSpeaker.DoesNotExist):
            return err("Unknown speaker.", 404)
        if AudioSpeaker.objects.filter(audio=a.image.audio, name__iexact=name).exclude(pk=speaker.pk).exists():
            return err("This speaker already exists.")
        speaker.name = name
        speaker.save(update_fields=["name"])
        return JsonResponse({"id": speaker.id, "name": speaker.name})
    if AudioSpeaker.objects.filter(audio=a.image.audio, name__iexact=name).exists():
        return err("This speaker already exists.")
    speaker = AudioSpeaker.objects.create(audio=a.image.audio, name=name)
    return JsonResponse({"id": speaker.id, "name": speaker.name})


@require_GET
@api("annotator")
def api_next(request, pid):
    p = get_object_or_404(request.user.projects, pk=pid)
    if request.user.decision == "rejected":
        return err("Your participation has been stopped by the administrator.", 403)
    if p.state != "active":
        return JsonResponse({"item": None, "closed": p.state})
    mine = _mine(request.user, p)
    counts = {"todo": mine.filter(annotated_at__isnull=True, skipped=False).count(),
              "skipped": mine.filter(annotated_at__isnull=True, skipped=True).count(), "rework": mine.filter(rework=True).count()}
    if request.GET.get("id", "").isdigit():  # data choisie dans « Browse »
        a = get_object_or_404(mine, pk=int(request.GET["id"]))
        return JsonResponse({"item": _item(a, readonly=bool(a.annotated_at) and not a.rework), "counts": counts})
    if request.GET.get("nav") in ("prev", "next") and request.GET.get("cur", "").isdigit():
        # flèches : on se déplace dans les data encore ouvertes (à faire, passées, à corriger) sans rien soumettre
        ids = list(mine.filter(Q(annotated_at__isnull=True) | Q(rework=True)).order_by("id").values_list("id", flat=True))
        cur = int(request.GET["cur"])
        if cur in ids:
            k = ids.index(cur) + (1 if request.GET["nav"] == "next" else -1)
            k %= len(ids)
        else:
            nxt = [x for x in ids if x > cur]
            k = ids.index(nxt[0]) if nxt else 0
        if not ids:
            return JsonResponse({"item": None, "counts": counts})
        a = get_object_or_404(mine, pk=ids[k])
        return JsonResponse({"item": _item(a), "counts": counts, "pos": k + 1, "open": len(ids)})
    skip = [int(x) for x in request.GET.get("exclude", "").split(",") if x.isdigit()]
    qs = mine.exclude(pk__in=skip).order_by("id")
    # corrections d'abord ; les data passées (skip) ne reviennent pas : elles attendent la décision de l'admin (ou Browse) ; le golden n'est jamais signalé
    a = qs.filter(rework=True).first() or qs.filter(annotated_at__isnull=True, skipped=False).first()
    return JsonResponse({"item": a and _item(a), "counts": counts})


@require_GET
@api("annotator")
def api_mine(request, pid):
    """« Browse » : toutes les data de l'annotateur dans ce projet, avec leur statut (golden jamais révélé)."""
    p = get_object_or_404(request.user.projects, pk=pid)
    rows, counts, group = [], Counter(), request.GET.get("group", "")
    names = {"todo": "todo", "skipped": "skipped", "rework": "rework"}
    for a in _mine(request.user, p).select_related("consensus").prefetch_related("reviews").order_by("id"):
        st = services.image_status(a)
        g = names.get(st, "submitted")
        counts[g] += 1
        counts["all"] += 1
        if group and group != g:
            continue
        img = a.image
        rows.append({"id": a.id, "code": services.item_code(img), "status": {"unreviewed": "submitted"}.get(st, st), "group": g, "kind": p.data_type,
                     "url": img_url(img) if img.file else "", "turl": thumb_url(img) if img.file else "", "w": img.width, "h": img.height,
                     "text": img.text[:400], "boxes": a.boxes if a.annotated_at else [], "comment": a.rework_comment if a.rework else ""})
    try:
        page, size = max(1, int(request.GET.get("page", 1))), 48
    except ValueError:
        page, size = 1, 48
    pages = max(1, -(-len(rows) // size))
    page = min(page, pages)
    return JsonResponse({"counts": dict(counts), "total": len(rows), "page": page, "pages": pages, "items": rows[(page - 1) * size: page * size]})


@require_POST
@api("annotator")
def api_skip(request, pk):
    a = get_object_or_404(Assignment, pk=pk, annotator=request.user, fix_by__isnull=True)
    if request.user.decision == "rejected":
        return err("Your participation has been stopped by the administrator.", 403)
    if a.image.project.state != "active":
        return err("This project is paused.", 403)
    if a.annotated_at:
        return err("This item was already submitted: it cannot be skipped.", 409)
    services.skip_assignment(a)
    return JsonResponse({"ok": True})


@require_POST
@api("annotator")
def api_submit(request, pk):
    a = get_object_or_404(Assignment, pk=pk, annotator=request.user, fix_by__isnull=True)
    if not (a.annotated_at is None or a.rework):
        return err("This item has already been submitted.", 409)
    if request.user.decision == "rejected":
        return err("Your participation has been stopped by the administrator.", 403)
    if a.image.project.state != "active":
        return err("This project is paused.", 403)
    d = body(request)
    try:
        boxes = _clean_annotations(a.image, d.get("boxes") or [])
    except ValueError as e:
        return err(str(e))
    services.submit_annotation(a, boxes, _seconds(d))
    return JsonResponse({"ok": True})


@require_GET
@api("admin", "reviewer")
def api_skipped_file(request):
    """Fichier CSV des data passées (skip) : tout pour l'admin, seulement les annotateurs supervisés pour un reviewer."""
    NM = name_map()
    qs = Assignment.objects.filter(skipped=True, annotated_at__isnull=True).select_related("image", "image__project", "annotator")
    if not request.user.is_manager:
        qs = qs.filter(annotator__memberships__reviewer=request.user, annotator__memberships__project=F("image__project")).distinct()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["project", "item", "name", "type", "annotator", "times_skipped", "skipped_at", "handled_by"])
    for a in qs.order_by("image__project_id", "id"):
        img = a.image
        who = NM[a.fix_by_id] if a.fix_by_id else ""
        w.writerow([img.project.name, services.item_code(img), img.original_name, img.project.data_type, NM[a.annotator_id], a.skip_count,
                    timezone.localtime(a.skipped_at).strftime("%Y-%m-%d %H:%M") if a.skipped_at else "", who])
    r = HttpResponse(out.getvalue().encode("utf-8-sig"), content_type="text/csv; charset=utf-8")
    r["Content-Disposition"] = 'attachment; filename="skipped_items.csv"'
    return r


@require_POST
@api("reviewer")
def api_take(request, pk):
    """Le reviewer prend une data passée par un de ses annotateurs pour l'annoter lui-même."""
    a = get_object_or_404(Assignment, pk=pk, skipped=True, annotated_at__isnull=True, fix_by__isnull=True,
                          annotator__memberships__reviewer=request.user, annotator__memberships__project=F("image__project"))
    services.reviewer_take(a, request.user)
    audit(request.user, "item_taken", f"{services.item_code(a.image)} ({a.image.project.name})")
    return JsonResponse({"ok": True})


# ---------- Reviewer ----------
@require_POST
@api("reviewer")
def api_review(request, pk):
    t = get_object_or_404(ReviewTask, pk=pk, reviewer=request.user)
    d = body(request)
    verdict = {"good": ReviewTask.VALID, "bad": ReviewTask.INVALID}.get(d.get("verdict"))
    comment = (d.get("comment") or "").strip()[:500]
    if not verdict:
        return err("Unknown verdict.")
    if verdict == ReviewTask.INVALID and not comment:
        return err("Please add a comment explaining what to fix.")
    # un verdict déjà rendu ne peut être changé que tant que l'annotateur n'a pas corrigé l'image
    if t.verdict != ReviewTask.PENDING and t.assignment.attempts > t.attempt:
        return err("This image was already corrected and re-submitted; review the new version instead.", 409)
    services.review_decision(t, verdict, comment)
    return JsonResponse({"ok": True})


@require_POST
@api("reviewer")
def api_fix(request, pk):
    """Le reviewer annote / corrige lui-même une data que l'admin lui a renvoyée ; elle est alors validée."""
    a = get_object_or_404(Assignment, pk=pk, fix_by=request.user, fixed_at__isnull=True)
    d = body(request)
    try:
        boxes = _clean_annotations(a.image, d.get("boxes") or [])
    except ValueError as e:
        return err(str(e))
    services.reviewer_fix(a, request.user, boxes, _seconds(d))
    audit(request.user, "item_fixed", f"{services.item_code(a.image)} ({a.image.project.name})")
    return JsonResponse({"ok": True})


# ---------- Administrateur : data passées (skip) ou non validées, à réaffecter ----------
def _usual_reviewer(a):
    m = ProjectMember.objects.filter(project=a.image.project, annotator=a.annotator).select_related("reviewer").first()
    return m.reviewer if m else services.pick_reviewer(a.image.project)


@require_GET
@api("admin")
def api_queue(request):
    """Data en attente d'une décision : passées par l'annotateur ou non validées par le reviewer + annotateurs candidats avec leur score global."""
    NM = name_map()
    base = Assignment.objects.filter(services.queue_q()).select_related("image", "image__project", "annotator")
    projects = [{"id": pr.id, "name": pr.name, "count": base.filter(image__project=pr).count()} for pr in Project.objects.all()]
    pid, reason = request.GET.get("project", ""), request.GET.get("reason", "")
    scoped = base.filter(image__project_id=int(pid)) if pid.isdigit() else base
    counts = {"all": scoped.count(), "rejected": scoped.filter(rework=True).count()}
    counts["skipped"] = counts["all"] - counts["rejected"]
    shown = scoped.filter(rework=True) if reason == "rejected" else scoped.filter(rework=False) if reason == "skipped" else scoped
    items = []
    for a in shown.order_by("image__project_id", "id")[:200]:
        img = a.image
        items.append({"aid": a.id, "code": services.item_code(img), "name": img.original_name, "kind": img.project.data_type,
                      "project_id": img.project_id, "project": img.project.name, "reason": services.queue_reason(a),
                      "annotator": NM[a.annotator_id], "annotator_id": a.annotator_id, "skips": a.skip_count, "attempts": a.attempts,
                      "comment": a.rework_comment if a.rework else "", "url": img_url(img) if img.file else "",
                      "turl": thumb_url(img) if img.file else "", "w": img.width, "h": img.height, "text": img.text[:600],
                      "boxes": a.boxes if a.annotated_at else []})
    candidates = []
    for u in User.objects.filter(role=User.ANNOTATOR, is_active=True).exclude(decision="rejected"):
        candidates.append({"id": u.id, "name": NM[u.id], **services.global_score(u)})
    candidates.sort(key=lambda c: (c["final"] is None, -(c["final"] or 0), c["name"].lower()))
    reviewers = [{"id": r.id, "name": NM[r.id]} for r in User.objects.filter(role=User.REVIEWER, is_active=True).order_by("first_name", "username")]
    return JsonResponse({"items": items, "total": shown.count(), "counts": counts, "projects": projects, "annotators": candidates, "reviewers": reviewers})


@require_POST
@api("admin")
def api_dispatch(request):
    """Décision de l'admin pour des data en attente : les envoyer à un reviewer (qui les corrige lui-même) ou à un annotateur choisi."""
    d, NM = body(request), name_map()
    ids = [int(x) for x in d.get("ids", []) if str(x).isdigit()][:500]
    items = list(Assignment.objects.filter(services.queue_q(), pk__in=ids).select_related("image", "image__project", "annotator"))
    if not items:
        return err("Select at least one item that is still waiting.")
    target = d.get("target")
    with transaction.atomic():
        if target == "annotator":
            ann = User.objects.filter(pk=d.get("annotator"), role=User.ANNOTATOR, is_active=True).first()
            if not ann:
                return err("Choose an annotator.")
            if ann.decision == "rejected":
                return err("This annotator was rejected: choose another one.")
            for a in items:
                services.send_to_annotator(a, ann)
            msg = f"{len(items)} item(s) assigned to {NM[ann.id]}."
            audit(request.user, "items_reassigned", f"{len(items)} item(s) → annotator {ann.username}")
        elif target == "reviewer":
            chosen = None
            if d.get("reviewer"):
                chosen = User.objects.filter(pk=d.get("reviewer"), role=User.REVIEWER, is_active=True).first()
                if not chosen:
                    return err("Unknown reviewer.")
            for a in items:
                services.send_to_reviewer(a, chosen or _usual_reviewer(a))
            msg = f"{len(items)} item(s) sent to {NM[chosen.id] if chosen else 'their reviewer'} to fix."
            audit(request.user, "items_sent_to_reviewer", f"{len(items)} item(s) → {chosen.username if chosen else 'usual reviewers'}")
        else:
            return err("Choose who handles these items: a reviewer or an annotator.")
    return JsonResponse({"ok": True, "message": msg, "count": len(items)})


# ---------- Suivi de l'avancement : temps actif, déclarations journalières, contrôle qualité, performance ----------
@require_POST
@api()
def api_heartbeat(request):
    """Pulsation envoyée toutes les 30 s par l'éditeur tant que la personne est active : temps de travail réel par jour."""
    d, u = body(request), request.user
    p = Project.objects.filter(pk=d.get("project")).first()
    if not p:
        return err("Unknown project.", 404)
    if not (p.members.filter(annotator=u).exists() or Assignment.objects.filter(image__project=p, fix_by=u).exists()):
        return err("You are not in this project.", 403)
    return JsonResponse({"seconds": tracking.heartbeat(u, p, d.get("seconds"))})


def _log_scope(u):
    qs = WorkLog.objects.filter(source=WorkLog.MANUAL).select_related("project")
    if u.is_manager:
        return qs
    if u.role == User.REVIEWER:
        return qs.filter(project__members__reviewer=u, project__members__annotator=F("user")).distinct()
    return qs.filter(user=u)


@require_GET
@api()
def api_worklogs(request):
    """Déclarations journalières (projets en suivi seul), filtrables par projet, annotateur, statut et période."""
    g, NM = request.GET, name_map()
    start, end = tracking.parse_period(g)
    qs = _log_scope(request.user).filter(date__gte=start, date__lte=end)
    if g.get("project", "").isdigit():
        qs = qs.filter(project_id=int(g["project"]))
    if g.get("user", "").isdigit():
        qs = qs.filter(user_id=int(g["user"]))
    if g.get("status") in ("submitted", "approved", "rejected"):
        qs = qs.filter(status=g["status"])
    return JsonResponse({"items": [tracking.log_dict(w, NM) for w in qs.order_by("-date", "user_id")[:500]], "start": str(start), "end": str(end)})


@require_POST
@api("annotator")
def api_worklog_save(request):
    """L'annotateur déclare sa journée sur un projet en suivi seul : heures, data faites, note. Modifiable tant que non contrôlée."""
    d, u = body(request), request.user
    p = get_object_or_404(u.projects, pk=d.get("project"))
    if p.mode != Project.TRACK:
        return err("Work is tracked automatically in this project.")
    if p.state != "active":
        return err("This project is paused.", 403)
    if u.decision == "rejected":
        return err("Your participation has been stopped by the administrator.", 403)
    day, today = parse_date(d.get("date") or "") or timezone.localdate(), timezone.localdate()
    if day > today or (today - day).days > 31:
        return err("You can declare a day of the last 31 days only.")
    try:
        hours, items = float(d.get("hours") or 0), int(d.get("items") or 0)
    except (TypeError, ValueError):
        return err("Hours and items must be numbers.")
    if not 0 < hours <= 16:
        return err("Hours must be between 0 and 16.")
    if not 0 <= items <= 100000:
        return err("The number of items is not valid.")
    w, _ = WorkLog.objects.get_or_create(user=u, project=p, date=day, source=WorkLog.MANUAL)
    if w.status == "approved":
        return err("This day was already checked by your reviewer: it cannot be changed.", 409)
    w.seconds, w.items, w.note, w.status = round(hours * 3600), items, (d.get("note") or "").strip()[:500], "submitted"
    w.save()
    m = ProjectMember.objects.filter(project=p, annotator=u).select_related("reviewer").first()
    if m:
        services.notify([m.reviewer], f"{u.display_name} declared {items} item(s) in {hours:g} h on {day} ({p.name}): quality check waiting.")
    return JsonResponse({"ok": True, "id": w.id})


@require_POST
@api("admin", "reviewer")
def api_worklog_qc(request, pk):
    """Contrôle qualité d'une déclaration : data contrôlées, data correctes, commentaire, approbation ou refus."""
    w, d = get_object_or_404(WorkLog, pk=pk, source=WorkLog.MANUAL), body(request)
    if not tracking.can_qc(request.user, w):
        return err("You are not the reviewer of this annotator.", 403)
    try:
        checked, correct = int(d.get("checked") or 0), int(d.get("correct") or 0)
    except (TypeError, ValueError):
        return err("Checked and correct must be numbers.")
    if not 0 <= correct <= checked or checked > max(w.items, 0):
        return err("Use 0 ≤ correct ≤ checked ≤ items declared.")
    status = d.get("status") if d.get("status") in ("approved", "rejected", "submitted") else "approved"
    comment = (d.get("comment") or "").strip()[:500]
    if status == "rejected" and not comment:
        return err("Please explain why the day is refused.")
    w.checked, w.correct, w.qc_comment, w.qc_by, w.status = checked, correct, comment, request.user, status
    w.save()
    q = f" — quality {pct(correct, checked)}%" if checked else ""
    services.notify([w.user], f"Your day {w.date} in {w.project.name} was {'approved' if status == 'approved' else 'refused' if status == 'rejected' else 'reopened'}{q}." + (f" {comment}" if comment else ""))
    audit(request.user, "worklog_checked", f"{w.user.username} {w.date} {w.project.name}: {status} {correct}/{checked}")
    return JsonResponse({"ok": True})


@require_POST
@api()
def api_worklog_delete(request, pk):
    w = get_object_or_404(_log_scope(request.user), pk=pk)
    if not request.user.is_manager and (w.user_id != request.user.id or w.status == "approved"):
        return err("This day can no longer be deleted.", 403)
    w.delete()
    return JsonResponse({"ok": True})


@require_GET
@api()
def api_performance(request):
    """Tableau de bord du suivi : par jour et par annotateur (heures, data, cadence, qualité), prévisions et alertes."""
    return JsonResponse(tracking.performance(request.user, request.GET))


@require_GET
@api()
def api_performance_export(request):
    content, fname = tracking.timesheet_csv(request.user, request.GET)
    audit(request.user, "timesheet_exported", fname)
    r = HttpResponse(content, content_type="text/csv; charset=utf-8")
    r["Content-Disposition"] = f'attachment; filename="{fname}"'
    return r


# ---------- Administrateur : barre « Consensus » ----------
CONS_GROUPS = {"pending": [ConsensusItem.PENDING], "rejected": [ConsensusItem.REJECTED], "validated": [ConsensusItem.VALIDATED],
               "sent": [ConsensusItem.TO_REVIEWER, ConsensusItem.TO_ANNOTATOR], "progress": [ConsensusItem.COLLECTING]}


def _cons_item(c, NM):
    img, det = c.image, c.detail or {}
    return {"id": c.id, "code": services.item_code(img), "name": img.original_name, "project_id": c.project_id, "project": c.project.name,
            "kind": c.project.data_type, "task": c.project.task, "status": c.status, "score": c.score, "min": c.project.consensus_min,
            "threshold": c.project.consensus_threshold, "avg": det.get("avg_similarity"), "group": det.get("group", []),
            "rep": det.get("representative"), "matrix": det.get("matrix", []), "categorical": det.get("categorical", False),
            "parts": [{"name": NM.get(p["user"], "?"), "uid": p["user"], "extra": p["extra"], "boxes": p["boxes"]} for p in det.get("participants", [])],
            "n": c.assignments.count(), "done": c.assignments.filter(annotated_at__isnull=False).count(),
            "url": img_url(img) if img.file else "", "turl": thumb_url(img) if img.file else "", "w": img.width, "h": img.height,
            "text": img.text[:3000], "duration": audio_duration(img),
            "final_source": c.final_source, "final_boxes": c.final_boxes, "sent_to": NM.get(c.sent_to_id, "") if c.sent_to_id else "",
            "decided_by": NM.get(c.decided_by_id, "") if c.decided_by_id else ""}


@require_GET
@api("admin")
def api_consensus(request):
    """Résultats du consensus : taux d'accord par data, annotations de chacun, état de la décision de l'admin."""
    NM, g = name_map(), request.GET
    base = ConsensusItem.objects.select_related("image", "project", "image__audio")
    projects = [{"id": p.id, "name": p.name, "count": base.filter(project=p).count(), "pending": base.filter(project=p, status=ConsensusItem.PENDING).count(),
                 "enabled": p.consensus} for p in Project.objects.all() if p.consensus or base.filter(project=p).exists()]
    scoped = base.filter(project_id=int(g["project"])) if g.get("project", "").isdigit() else base
    counts = {k: scoped.filter(status__in=v).count() for k, v in CONS_GROUPS.items()}
    counts["all"] = scoped.count()
    scores = [s for s in scoped.exclude(score__isnull=True).values_list("score", flat=True)]
    group = g.get("group", "pending")
    shown = scoped.filter(status__in=CONS_GROUPS[group]) if group in CONS_GROUPS else scoped
    try:
        page, size = max(1, int(g.get("page", 1))), 20
    except ValueError:
        page, size = 1, 20
    pages = max(1, -(-shown.count() // size))
    page = min(page, pages)
    rows = shown.order_by("-computed_at", "-id")[(page - 1) * size: page * size]
    return JsonResponse({"items": [_cons_item(c, NM) for c in rows], "counts": counts, "projects": projects, "total": shown.count(), "page": page, "pages": pages,
                         "avg": round(sum(scores) / len(scores)) if scores else None})


@require_GET
@api("admin")
def api_consensus_ranking(request, pk):
    """Annotateurs disponibles pour une data non validée, classés selon leurs points ; reviewers disponibles."""
    c = get_object_or_404(ConsensusItem.objects.select_related("project"), pk=pk)
    NM = name_map()
    busy = set(c.assignments.values_list("annotator_id", flat=True))
    rows = consensus.points_table(busy)
    rows.sort(key=lambda r: (-r["points"], -(r["quality"] or 0), NM[r["id"]].lower()))
    for i, r in enumerate(rows, 1):
        r["rank"], r["name"] = i, NM[r["id"]]
    mem = {m.annotator_id: m.project_id for m in c.project.members.all()}
    for r in rows:
        r["member"] = r["id"] in mem
    usual = ProjectMember.objects.filter(project=c.project, annotator=consensus.primary_assignment(c).annotator).select_related("reviewer").first()
    reviewers = [{"id": r.id, "name": NM[r.id]} for r in User.objects.filter(role=User.REVIEWER, is_active=True).order_by("first_name", "username")]
    return JsonResponse({"annotators": rows, "reviewers": reviewers, "usual_reviewer": usual.reviewer_id if usual else None})


@require_POST
@api("admin")
def api_consensus_decision(request, pk):
    c = get_object_or_404(ConsensusItem.objects.select_related("image", "project"), pk=pk)
    verdict = body(request).get("decision")
    if verdict not in ("valid", "invalid"):
        return err("Unknown decision.")
    try:
        consensus.decide(c, request.user, verdict == "valid")
    except ValueError as exc:
        return err(str(exc), 409)
    return JsonResponse({"ok": True, "status": c.status})


@require_POST
@api("admin")
def api_consensus_dispatch(request, pk):
    """Orientation d'une data non validée : vers un reviewer (qui l'annote lui-même) ou vers l'annotateur choisi."""
    c = get_object_or_404(ConsensusItem.objects.select_related("image", "project"), pk=pk)
    d, NM = body(request), name_map()
    try:
        if d.get("target") == "reviewer":
            r = User.objects.filter(pk=d.get("reviewer"), role=User.REVIEWER, is_active=True).first() if d.get("reviewer") else None
            if r is None:
                prim = consensus.primary_assignment(c)
                m = ProjectMember.objects.filter(project=c.project, annotator=prim.annotator).select_related("reviewer").first()
                r = m.reviewer if m else services.pick_reviewer(c.project)
            consensus.send_to_reviewer(c, r, request.user)
            msg = f"{services.item_code(c.image)} sent to reviewer {NM[r.id]}."
        elif d.get("target") == "annotator":
            ann = User.objects.filter(pk=d.get("annotator"), role=User.ANNOTATOR, is_active=True).first()
            if not ann:
                return err("Choose an annotator.")
            if ann.decision == "rejected":
                return err("This annotator was rejected: choose another one.")
            consensus.send_to_annotator(c, ann, request.user)
            msg = f"{services.item_code(c.image)} sent to annotator {NM[ann.id]}."
        else:
            return err("Choose who handles this item: a reviewer or an annotator.")
    except ValueError as exc:
        return err(str(exc), 409)
    return JsonResponse({"ok": True, "message": msg, "status": c.status})


# ---------- Administrateur : barre « Data Validated / Exported » ----------
@require_GET
@api("admin")
def api_validated(request):
    """Data validées d'un projet : validées par un reviewer (ou par consensus) et data conformes au Golden Standard."""
    NM, g = name_map(), request.GET
    projects = list(Project.objects.all())
    pr = next((p for p in projects if str(p.id) == g.get("project", "")), None)
    out = {"projects": [{"id": p.id, "name": p.name, "data_type": p.data_type, "task": p.task} for p in projects], "project": pr.id if pr else None,
           "items": [], "counts": {"all": 0, "reviewer": 0, "consensus": 0, "golden": 0}, "total": 0, "page": 1, "pages": 1}
    if not pr:
        return JsonResponse(out)
    records, _ = exports.collect_validated(pr)
    out["counts"] = {"all": len(records), **{k: sum(1 for r in records if r["source"] == k) for k in ("reviewer", "consensus", "golden")}}
    src = g.get("source", "")
    rows = [r for r in records if not src or r["source"] == src]
    try:
        page, size = max(1, int(g.get("page", 1))), 24
    except ValueError:
        page, size = 1, 24
    pages = max(1, -(-len(rows) // size))
    page = min(page, pages)
    members = {m.annotator_id: m.reviewer_id for m in pr.members.all()}
    items = []
    for r in rows[(page - 1) * size: page * size]:
        img = r["image"]
        items.append({"image_id": img.id, "code": services.item_code(img), "name": img.original_name, "kind": pr.data_type, "task": pr.task, "text": img.text[:3000],
                      "url": img_url(img) if img.file else "", "turl": thumb_url(img) if img.file else "", "w": img.width, "h": img.height, "duration": audio_duration(img),
                      "boxes": r["boxes"], "source": r["source"], "annotator": r["annotator"], "golden": img.is_golden,
                      "golden_boxes": img.golden_boxes if img.is_golden else None, "labels": pr.label_list})
    out.update(items=items, total=len(rows), page=page, pages=pages, labels=pr.label_list)
    return JsonResponse(out)


@require_GET
@api("admin")
def api_validated_export(request, pid):
    """« Export This Data » : exactement les data validées / conformes affichées (option : une seule origine)."""
    p = get_object_or_404(Project, pk=pid)
    params = exports.parse_params(request.GET, p.data_type, p.task)
    records, _ = exports.collect_validated(p)
    src = request.GET.get("source", "")
    if src:
        records = [r for r in records if r["source"] == src]
    if not records:
        return err("There is no validated data to export yet.", 404)
    content, fname, mime = exports.build(p, params, records=records)
    audit(request.user, "validated_data_exported", f"{p.name}: {params['fmt']} · {len(records)} item(s)")
    resp = FileResponse(content, content_type=mime) if hasattr(content, "read") else HttpResponse(content, content_type=mime)
    resp["Content-Disposition"] = f'attachment; filename="validated_{fname}"'
    return resp
