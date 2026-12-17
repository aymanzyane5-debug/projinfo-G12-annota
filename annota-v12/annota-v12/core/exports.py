"""Export du jeu de données propre : images → COCO, YOLO, Pascal VOC, CSV ; textes → JSON, JSONL, CSV.

Une image est exportée si son annotation est fiable :
  · golden            → les boîtes du golden (vérité terrain), si l'option est cochée ;
  · validated         → validée par un reviewer (y compris après correction) ;
  · unreviewed        → non contrôlée, uniquement si l'annotateur a une qualité finale ≥ seuil (option) ;
  · rework / in_review / todo → jamais exportées."""
import csv
import io
import json
import os
import re
import tempfile
import zipfile
from collections import Counter
from xml.sax.saxutils import escape

from PIL import Image as PILImage, ImageDraw

from . import services
from .models import Assignment, Project

FORMATS = {"coco": ("json", "application/json"), "yolo": ("zip", "application/zip"),
           "voc": ("zip", "application/zip"), "annotated": ("zip", "application/zip"), "csv": ("csv", "text/csv"),
           "json": ("json", "application/json"), "jsonl": ("jsonl", "application/x-ndjson")}
IMAGE_FORMATS, TEXT_FORMATS, CLASSIFY_FORMATS = ("coco", "yolo", "voc", "csv", "annotated"), ("json", "jsonl", "csv"), ("csv", "json", "jsonl", "annotated")
FORMATS["yoloseg"] = ("zip", "application/zip")
TASK_FORMATS = {"polygon": ("coco", "yoloseg", "json", "csv", "annotated"), "keypoint": ("json", "coco", "csv", "annotated"), "multilabel": ("csv", "json", "jsonl"),
                "transcribe": ("csv", "json", "jsonl"), "timestamp": ("csv", "json", "jsonl")}


def parse_params(get, data_type="image", task="detect"):
    flag = lambda k, d: get.get(k, d) in ("1", "true", "on")
    try:
        min_q = min(max(int(get.get("min_quality", 80)), 0), 100)
    except ValueError:
        min_q = 80
    allowed = TASK_FORMATS.get(task) or (CLASSIFY_FORMATS if task == "classify" else TEXT_FORMATS if data_type == "text" else IMAGE_FORMATS)
    return {"fmt": get.get("fmt") if get.get("fmt") in allowed else allowed[0], "images": flag("images", "0"),
            "golden": flag("golden", "1"), "unreviewed": flag("unreviewed", "0"), "min_quality": min_q}


def collect(project, p):
    """Retourne (records, résumé). record = dict(image, boxes, status, annotator)."""
    quality = {m.annotator_id: services.annotator_scores(project, m.annotator)["final"] for m in project.members.select_related("annotator")}
    assigns = {a.image_id: a for a in Assignment.objects.filter(image__project=project, consensus_extra=False)
               .select_related("annotator", "consensus").prefetch_related("reviews")}
    records, summary = [], Counter()
    for img in project.images.all():
        a = assigns.get(img.id)
        st = services.image_status(a)
        if img.is_golden:
            summary["golden"] += 1
            if p["golden"]:
                records.append({"image": img, "boxes": img.golden_boxes, "status": "golden", "annotator": ""})
            continue
        if st == "validated":
            ok = True
            c = a.consensus if a.consensus_id else None
            if c and c.status == "validated":  # validée par consensus : annotation retenue par l'admin
                records.append({"image": img, "boxes": c.final_boxes, "status": st, "annotator": "consensus" if c.final_source == "consensus" else a.annotator.username})
                summary[st] += 1
                continue
        elif st == "unreviewed":
            ok = p["unreviewed"] and quality.get(a.annotator_id, 0) >= p["min_quality"]
            summary["unreviewed_included" if ok else "unreviewed_excluded"] += 1
        else:
            ok = False
        summary[st] += 0 if st == "unreviewed" else 1
        if ok:
            records.append({"image": img, "boxes": a.boxes, "status": st, "annotator": a.annotator.username})
    summary["selected"] = len(records)
    summary["boxes"] = sum(len(r["boxes"]) for r in records)
    summary["total"] = project.images.count()
    keys = ("total", "selected", "boxes", "golden", "validated", "unreviewed_included", "unreviewed_excluded", "in_review", "rework",
            "todo", "skipped", "with_reviewer", "unassigned", "consensus")
    return records, {k: summary.get(k, 0) for k in keys}


def collect_validated(project):
    """Data fiables d'un projet pour la barre « Data Validated / Exported » :
      · validées par un reviewer (y compris après correction) ou par le consensus de l'admin → annotation retenue ;
      · golden bien annotées par l'annotateur (conformes au Golden Standard) → annotation de référence.
    Retourne (records, résumé) ; record = dict(image, boxes, status, annotator, source) avec source reviewer · consensus · golden."""
    assigns = {a.image_id: a for a in Assignment.objects.filter(image__project=project, consensus_extra=False)
               .select_related("annotator", "first_annotator", "consensus").prefetch_related("reviews")}
    records, summary = [], Counter()
    for img in project.images.all():
        a = assigns.get(img.id)
        if a is None:
            continue
        if img.is_golden:
            if a.annotated_at and services.matches(a.first_boxes, img.golden_boxes, project.data_type, project.task):
                records.append({"image": img, "boxes": img.golden_boxes, "status": "golden", "source": "golden",
                                "annotator": (a.first_annotator or a.annotator).username})
            continue
        if services.image_status(a) != "validated":
            continue
        c = a.consensus if a.consensus_id else None
        if c and c.status == "validated":
            by_consensus = c.final_source == "consensus"
            records.append({"image": img, "boxes": c.final_boxes, "status": "validated", "source": "consensus" if by_consensus else "reviewer",
                            "annotator": "consensus" if by_consensus else a.annotator.username})
        else:
            records.append({"image": img, "boxes": a.boxes, "status": "validated", "source": "reviewer", "annotator": a.annotator.username})
    for r in records:
        summary[r["source"]] += 1
    return records, {"selected": len(records), **{k: summary.get(k, 0) for k in ("reviewer", "consensus", "golden")}}


def _names(records):
    """Nom de fichier unique et sûr pour chaque image."""
    safe = lambda s: re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.basename(s)) or "image"
    count = Counter(safe(r["image"].original_name) for r in records)
    return {r["image"].id: (safe(r["image"].original_name) if count[safe(r["image"].original_name)] == 1
                            else f"{r['image'].id}_{safe(r['image'].original_name)}") for r in records}


def _px(img, b):
    return [round(b["x"] * img.width, 2), round(b["y"] * img.height, 2), round(b["w"] * img.width, 2), round(b["h"] * img.height, 2)]


def build_text(project, records, p):
    """Textes : une entrée par texte, avec la liste des mots repérés (label, positions, mot)."""
    slug = re.sub(r"[^A-Za-z0-9]+", "_", project.name).strip("_") or "project"
    ext, mime = FORMATS[p["fmt"]]
    fname = f"{slug}_{p['fmt']}.{ext}"
    rows = []
    for r in records:
        img = r["image"]
        spans = [{"label": b["label"], "start": b["start"], "end": b["end"], "text": services.u16slice(img.text, b["start"], b["end"])}
                 for b in sorted(r["boxes"], key=lambda b: b["start"])]
        rows.append({"id": img.original_name, "text": img.text, "annotations": spans, "flagged": bool(spans),
                     "status": r["status"], "annotator": r["annotator"]})
    if p["fmt"] == "jsonl":
        return "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows).encode("utf-8"), fname, mime
    if p["fmt"] == "csv":
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["id", "text", "label", "start", "end", "span_text", "status", "annotator"])
        for x in rows:
            if not x["annotations"]:
                w.writerow([x["id"], x["text"], "", "", "", "", x["status"], x["annotator"]])
            for a in x["annotations"]:
                w.writerow([x["id"], x["text"], a["label"], a["start"], a["end"], a["text"], x["status"], x["annotator"]])
        return out.getvalue().encode("utf-8-sig"), fname, mime
    doc = {"project": project.name, "labels": project.label_list, "items": rows}
    return json.dumps(doc, indent=1, ensure_ascii=False).encode("utf-8"), fname, mime


def build_classify(project, records, p):
    """Classification (images ou textes) : une ligne par data avec son label."""
    slug = re.sub(r"[^A-Za-z0-9]+", "_", project.name).strip("_") or "project"
    ext, mime = FORMATS[p["fmt"]]
    fname = f"{slug}_{p['fmt']}.{ext}"
    is_text = project.data_type == "text"
    rows = [{"id": r["image"].original_name, **({"text": r["image"].text} if is_text else {}),
             "label": (r["boxes"][0]["label"] if r["boxes"] else ""), "status": r["status"], "annotator": r["annotator"]} for r in records]
    if p["fmt"] == "jsonl":
        return "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows).encode("utf-8"), fname, mime
    if p["fmt"] == "csv":
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["id", *(["text"] if is_text else []), "label", "status", "annotator"])
        for x in rows:
            w.writerow([x["id"], *([x["text"]] if is_text else []), x["label"], x["status"], x["annotator"]])
        return out.getvalue().encode("utf-8-sig"), fname, mime
    return json.dumps({"project": project.name, "labels": project.label_list, "items": rows}, indent=1, ensure_ascii=False).encode("utf-8"), fname, mime


def build_annotated(project, records):
    """ZIP d'inspection : chaque image annotée est rendue avec ses rectangles, polygones ou points.
    Les données structurées sont également incluses dans annotations.json."""
    slug = re.sub(r"[^A-Za-z0-9]+", "_", project.name).strip("_") or "project"
    fname = f"{slug}_annotated.zip"
    colors = [(169,155,255), (52,211,153), (245,158,11), (56,189,248),
              (244,114,182), (248,113,113), (132,204,22), (251,146,60)]
    names = _names(records)
    tmp = tempfile.TemporaryFile()
    manifest = {"project": project.name, "task": project.task, "labels": project.label_list, "items": []}

    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for r in records:
            img = r["image"]
            if not img.file:
                continue
            source = PILImage.open(img.file.path).convert("RGB")
            canvas = source.copy()
            draw = ImageDraw.Draw(canvas)
            for box in r["boxes"]:
                label = str(box.get("label", ""))
                try:
                    idx = project.label_list.index(label)
                except ValueError:
                    idx = sum(ord(c) for c in label) % len(colors)
                color = colors[idx % len(colors)]
                if project.task == Project.POLYGON and box.get("points"):
                    pts = [(round(p[0] * source.width), round(p[1] * source.height)) for p in box["points"]]
                    if len(pts) >= 3:
                        draw.polygon(pts, outline=color, width=4)
                    if pts:
                        draw.text((pts[0][0] + 3, max(2, pts[0][1] - 18)), label, fill=color)
                elif project.task == Project.KEYPOINT:
                    if box.get("x") is not None and box.get("y") is not None:
                        x, y = round(box["x"] * source.width), round(box["y"] * source.height)
                        draw.ellipse((x - 5, y - 5, x + 5, y + 5), fill=color, outline="white", width=2)
                        draw.text((x + 7, max(2, y - 12)), label, fill=color)
                elif box.get("w") is not None and box.get("h") is not None:
                    x, y = round(box["x"] * source.width), round(box["y"] * source.height)
                    x2, y2 = round((box["x"] + box["w"]) * source.width), round((box["y"] + box["h"]) * source.height)
                    draw.rectangle((x, y, x2, y2), outline=color, width=4)
                    draw.rectangle((x, max(0, y - 24), min(source.width, x + max(40, 8 * len(label))), y), fill=color)
                    draw.text((x + 4, max(2, y - 20)), label, fill="white")
                elif box.get("label"):
                    draw.rectangle((4, 4, min(source.width - 5, 4 + 9 * len(label) + 12), 36), fill=color)
                    draw.text((10, 10), label, fill="white")

            base_name = os.path.splitext(names[img.id])[0]
            out_name = f"annotated/{base_name}.jpg"
            rendered = io.BytesIO()
            canvas.save(rendered, format="JPEG", quality=92)
            z.writestr(out_name, rendered.getvalue())
            manifest["items"].append({
                "image": names[img.id], "annotated_image": out_name,
                "width": img.width, "height": img.height, "status": r["status"],
                "annotator": r["annotator"], "annotations": r["boxes"]
            })

    with zipfile.ZipFile(tmp, "a", zipfile.ZIP_DEFLATED) as z:
        z.writestr("annotations.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    tmp.seek(0)
    return tmp, fname, "application/zip"


def build(project, p, records=None):
    """Retourne (contenu_ou_fichier, nom, mime). Les zip sont écrits dans un fichier temporaire.
    `records` : liste déjà choisie (barre « Data Validated / Exported ») ; sinon sélection de l'onglet Export du projet."""
    if records is None:
        records, _ = collect(project, p)
    if p["fmt"] == "annotated":
        if project.data_type != Project.IMAGE:
            return build_text(project, records, p) if project.data_type == Project.TEXT else build_classify(project, records, p)
        return build_annotated(project, records)
    if project.task in TASK_FORMATS:
        return build_new(project, records, p)
    if project.task == "classify":
        return build_classify(project, records, p)
    if project.data_type == "text":
        return build_text(project, records, p)
    names, classes = _names(records), project.label_list
    cid = {c: i for i, c in enumerate(classes)}
    slug = re.sub(r"[^A-Za-z0-9]+", "_", project.name).strip("_") or "project"
    ext, mime = FORMATS[p["fmt"]]
    fname = f"{slug}_{p['fmt']}.{ext}"
    if p["fmt"] == "coco":
        images, anns = [], []
        for r in records:
            img = r["image"]
            images.append({"id": img.id, "file_name": names[img.id], "width": img.width, "height": img.height})
            for b in r["boxes"]:
                x, y, w, h = _px(img, b)
                anns.append({"id": len(anns) + 1, "image_id": img.id, "category_id": cid[b["label"]] + 1, "bbox": [x, y, w, h],
                             "area": round(w * h, 2), "iscrowd": 0, "attributes": {"status": r["status"], "annotator": r["annotator"]}})
        doc = {"info": {"description": project.name, "contributor": "Annota"}, "images": images, "annotations": anns,
               "categories": [{"id": i + 1, "name": c} for i, c in enumerate(classes)]}
        return json.dumps(doc, indent=1, ensure_ascii=False).encode("utf-8"), fname, mime
    if p["fmt"] == "csv":
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["image", "width", "height", "label", "x", "y", "w", "h", "status", "annotator"])
        for r in records:
            img = r["image"]
            if not r["boxes"]:
                w.writerow([names[img.id], img.width, img.height, "", "", "", "", "", r["status"], r["annotator"]])
            for b in r["boxes"]:
                w.writerow([names[img.id], img.width, img.height, b["label"], *_px(img, b), r["status"], r["annotator"]])
        return out.getvalue().encode("utf-8-sig"), fname, mime
    tmp = tempfile.TemporaryFile()
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        if p["fmt"] == "yolo":
            z.writestr("classes.txt", "\n".join(classes) + "\n")
            z.writestr("data.yaml", "path: .\ntrain: images\nval: images\nnc: %d\nnames: %s\n" % (len(classes), json.dumps(classes, ensure_ascii=False)))
        for r in records:
            img, stem = r["image"], os.path.splitext(names[r["image"].id])[0]
            if p["fmt"] == "yolo":
                lines = [f"{cid[b['label']]} {b['x'] + b['w'] / 2:.6f} {b['y'] + b['h'] / 2:.6f} {b['w']:.6f} {b['h']:.6f}" for b in r["boxes"]]
                z.writestr(f"labels/{stem}.txt", "\n".join(lines) + ("\n" if lines else ""))
            else:
                objs = "".join("<object><name>%s</name><pose>Unspecified</pose><truncated>0</truncated><difficult>0</difficult>"
                               "<bndbox><xmin>%d</xmin><ymin>%d</ymin><xmax>%d</xmax><ymax>%d</ymax></bndbox></object>" % (
                                   escape(b["label"]), round(b["x"] * img.width), round(b["y"] * img.height),
                                   round((b["x"] + b["w"]) * img.width), round((b["y"] + b["h"]) * img.height)) for b in r["boxes"])
                z.writestr(f"Annotations/{stem}.xml", "<annotation><folder>JPEGImages</folder><filename>%s</filename>"
                           "<size><width>%d</width><height>%d</height><depth>3</depth></size><segmented>0</segmented>%s</annotation>"
                           % (escape(names[img.id]), img.width, img.height, objs))
            if p["images"]:
                z.write(img.file.path, ("images/" if p["fmt"] == "yolo" else "JPEGImages/") + names[img.id], compress_type=zipfile.ZIP_STORED)
    tmp.seek(0)
    return tmp, fname, mime


def _poly_px(img, pts):
    return [[round(x * img.width, 2), round(y * img.height, 2)] for x, y in pts]


def build_new(project, records, p):
    """Polygones (COCO segmentation, YOLO-seg, JSON, CSV), points clés (JSON, COCO, CSV), multi-labels et transcriptions (CSV, JSON, JSONL)."""
    slug = re.sub(r"[^A-Za-z0-9]+", "_", project.name).strip("_") or "project"
    ext, mime = FORMATS[p["fmt"]]
    fname, task, is_text = f"{slug}_{p['fmt']}.{ext}", project.task, project.data_type == "text"
    classes = project.label_list
    cid = {c: i for i, c in enumerate(classes)}
    names = _names(records) if not is_text else {r["image"].id: r["image"].original_name for r in records}

    def base(r):
        img = r["image"]
        d = {"id": names[img.id]}
        if is_text:
            d["text"] = img.text
        elif project.data_type == "audio":
            d["audio"] = img.original_name
            if task == "timestamp":
                try:
                    d["duration"] = float(img.audio.duration)
                except Exception:
                    d["duration"] = 0.0
        else:
            d.update(width=img.width, height=img.height)
        if project.data_type == "audio" and task != "timestamp":
            try:
                transcription = img.audio.transcription
                d["corrected_text"] = transcription.corrected_text
                d["raw_text"] = transcription.raw_text
                d["language"] = transcription.detected_language or transcription.language
                d["segments"] = [{"start": float(s.start), "end": float(s.end), "text": s.text,
                                  "speaker": s.speaker.name if s.speaker_id else None,
                                  "validated": s.validated}
                                 for s in transcription.segments.select_related("speaker")]
            except Exception:
                d.update(corrected_text="", raw_text="", language="", segments=[])
        return d

    if task == "timestamp":  # balises temporelles : une ligne par balise (début / fin en secondes)
        rows = [{**base(r), "annotations": [{"label": b["label"], "start": b["start"], "end": b["end"], "duration": round(b["end"] - b["start"], 3)} for b in r["boxes"]],
                 "status": r["status"], "annotator": r["annotator"]} for r in records]
        if p["fmt"] == "jsonl":
            return "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows).encode("utf-8"), fname, mime
        if p["fmt"] == "csv":
            out = io.StringIO()
            w = csv.writer(out)
            w.writerow(["id", "audio", "duration", "label", "start", "end", "segment_duration", "status", "annotator"])
            for x in rows:
                if not x["annotations"]:
                    w.writerow([x["id"], x.get("audio", ""), x.get("duration", ""), "", "", "", "", x["status"], x["annotator"]])
                for a in x["annotations"]:
                    w.writerow([x["id"], x.get("audio", ""), x.get("duration", ""), a["label"], a["start"], a["end"], a["duration"], x["status"], x["annotator"]])
            return out.getvalue().encode("utf-8-sig"), fname, mime
        return json.dumps({"project": project.name, "task": task, "labels": classes, "items": rows}, indent=1, ensure_ascii=False).encode("utf-8"), fname, mime

    if task in ("multilabel", "transcribe"):
        rows = []
        for r in records:
            d = base(r)
            if task == "multilabel":
                d["labels"] = [b["label"] for b in r["boxes"]]
            else:
                d["transcription"] = (r["boxes"][0].get("text", "") if r["boxes"] else "")
                if r["boxes"] and r["boxes"][0].get("label"):
                    d["label"] = r["boxes"][0]["label"]
            rows.append({**d, "status": r["status"], "annotator": r["annotator"]})
        if p["fmt"] == "jsonl":
            return "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows).encode("utf-8"), fname, mime
        if p["fmt"] == "csv":
            out = io.StringIO()
            w = csv.writer(out)
            if task == "multilabel":  # une colonne 0/1 par label (format « one-hot » prêt pour l'entraînement)
                w.writerow(["id", *(["text"] if is_text else []), *classes, "labels", "status", "annotator"])
                for x in rows:
                    w.writerow([x["id"], *([x["text"]] if is_text else []), *[int(c in x["labels"]) for c in classes], "|".join(x["labels"]), x["status"], x["annotator"]])
            else:
                w.writerow(["id", *(["text"] if is_text else []), "transcription", "status", "annotator"])
                for x in rows:
                    w.writerow([x["id"], *([x["text"]] if is_text else []), x["transcription"], x["status"], x["annotator"]])
            if project.data_type == "audio":
                out.seek(0); out.truncate(0)
                w = csv.writer(out)
                w.writerow(["id", "audio", "corrected_text", "raw_text", "language", "segment_start", "segment_end", "segment_text", "speaker", "validated", "status", "annotator"])
                for x in rows:
                    segs = x.get("segments") or [{}]
                    for s in segs:
                        w.writerow([x["id"], x.get("audio", ""), x.get("corrected_text", ""), x.get("raw_text", ""), x.get("language", ""),
                                    s.get("start", ""), s.get("end", ""), s.get("text", ""), s.get("speaker", ""), s.get("validated", ""), x["status"], x["annotator"]])
            return out.getvalue().encode("utf-8-sig"), fname, mime
        return json.dumps({"project": project.name, "task": task, "labels": classes, "items": rows}, indent=1, ensure_ascii=False).encode("utf-8"), fname, mime

    if p["fmt"] == "coco":
        images, anns = [], []
        for r in records:
            img = r["image"]
            images.append({"id": img.id, "file_name": names[img.id], "width": img.width, "height": img.height})
            for b in r["boxes"]:
                if task == "polygon":
                    px = _poly_px(img, b["points"])
                    xs, ys = [q[0] for q in px], [q[1] for q in px]
                    area = abs(sum(px[i][0] * px[i - 1][1] - px[i - 1][0] * px[i][1] for i in range(len(px)))) / 2
                    anns.append({"id": len(anns) + 1, "image_id": img.id, "category_id": cid[b["label"]] + 1, "segmentation": [[c for q in px for c in q]],
                                 "bbox": [min(xs), min(ys), round(max(xs) - min(xs), 2), round(max(ys) - min(ys), 2)], "area": round(area, 2), "iscrowd": 0})
                else:
                    x, y = round(b["x"] * img.width, 2), round(b["y"] * img.height, 2)
                    anns.append({"id": len(anns) + 1, "image_id": img.id, "category_id": cid[b["label"]] + 1, "keypoints": [x, y, 2], "num_keypoints": 1,
                                 "bbox": [x, y, 0, 0], "area": 0, "iscrowd": 0})
        doc = {"info": {"description": project.name, "contributor": "Annota"}, "images": images, "annotations": anns,
               "categories": [{"id": i + 1, "name": c, **({"keypoints": [c], "skeleton": []} if task == "keypoint" else {})} for i, c in enumerate(classes)]}
        return json.dumps(doc, indent=1, ensure_ascii=False).encode("utf-8"), fname, mime
    if p["fmt"] == "csv":
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["image", "width", "height", "label", *(["points_px"] if task == "polygon" else ["x", "y"]), "status", "annotator"])
        for r in records:
            img = r["image"]
            if not r["boxes"]:
                w.writerow([names[img.id], img.width, img.height, "", *([""] if task == "polygon" else ["", ""]), r["status"], r["annotator"]])
            for b in r["boxes"]:
                pos = [" ".join(f"{x},{y}" for x, y in _poly_px(img, b["points"]))] if task == "polygon" else [round(b["x"] * img.width, 2), round(b["y"] * img.height, 2)]
                w.writerow([names[img.id], img.width, img.height, b["label"], *pos, r["status"], r["annotator"]])
        return out.getvalue().encode("utf-8-sig"), fname, mime
    if p["fmt"] == "json":
        rows = [{**base(r), "annotations": [{**b, **({"points_px": _poly_px(r["image"], b["points"])} if task == "polygon" else
                                                     {"x_px": round(b["x"] * r["image"].width, 2), "y_px": round(b["y"] * r["image"].height, 2)})}
                                            for b in r["boxes"]], "status": r["status"], "annotator": r["annotator"]} for r in records]
        return json.dumps({"project": project.name, "task": task, "labels": classes, "items": rows}, indent=1, ensure_ascii=False).encode("utf-8"), fname, mime
    tmp = tempfile.TemporaryFile()  # YOLO segmentation : « classe x1 y1 x2 y2 … » normalisés, une ligne par polygone
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("classes.txt", "\n".join(classes) + "\n")
        z.writestr("data.yaml", "path: .\ntrain: images\nval: images\nnc: %d\nnames: %s\n" % (len(classes), json.dumps(classes, ensure_ascii=False)))
        for r in records:
            stem = os.path.splitext(names[r["image"].id])[0]
            lines = [f"{cid[b['label']]} " + " ".join(f"{x:.6f} {y:.6f}" for x, y in b["points"]) for b in r["boxes"]]
            z.writestr(f"labels/{stem}.txt", "\n".join(lines) + ("\n" if lines else ""))
            if p["images"]:
                z.write(r["image"].file.path, "images/" + names[r["image"].id], compress_type=zipfile.ZIP_STORED)
    tmp.seek(0)
    return tmp, fname, mime
