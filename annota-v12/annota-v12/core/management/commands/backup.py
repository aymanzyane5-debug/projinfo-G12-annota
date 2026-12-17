"""Sauvegarde complète : python manage.py backup [--no-media] [--out dossier]
Crée une archive zip (dump de la base, portable SQLite/PostgreSQL + images)."""
import io
import zipfile
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Sauvegarde la base (dump JSON) et les images dans une archive zip."

    def add_arguments(self, parser):
        parser.add_argument("--no-media", action="store_true", help="ne pas inclure les images")
        parser.add_argument("--out", default=str(Path(settings.DATA_DIR) / "backups"))

    def handle(self, *args, **opts):
        out = Path(opts["out"])
        out.mkdir(parents=True, exist_ok=True)
        target = out / f"annota-{datetime.now():%Y%m%d-%H%M%S}.zip"
        dump = io.StringIO()
        call_command("dumpdata", "--natural-foreign", "--exclude", "contenttypes", "--exclude", "sessions", "--indent", "1", stdout=dump)
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("dump.json", dump.getvalue())
            if not opts["no_media"]:
                root = Path(settings.MEDIA_ROOT)
                for f in root.rglob("*") if root.exists() else []:
                    if f.is_file():
                        z.write(f, "media/" + f.relative_to(root).as_posix(), compress_type=zipfile.ZIP_STORED)
        self.stdout.write(self.style.SUCCESS(f"Sauvegarde créée : {target}  (restauration : loaddata dump.json + copie du dossier media/)"))
