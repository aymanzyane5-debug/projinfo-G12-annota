from django.core.management.base import BaseCommand
from django.db import transaction

from core import audio
from core.models import TranscriptionJob


class Command(BaseCommand):
    help = "Process queued Annota transcription/diarization jobs outside HTTP workers."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Process at most one job.")

    def handle(self, *args, **options):
        count = 0
        while True:
            with transaction.atomic():
                # skip_locked makes this safe to run from several worker processes
                job = (TranscriptionJob.objects.select_for_update(skip_locked=True)
                       .filter(status=TranscriptionJob.QUEUED).order_by("created_at", "id").first())
                if not job:
                    break
                job.status = TranscriptionJob.RUNNING
                job.save(update_fields=["status"])
            # Reload outside the database lock; audio.run records every outcome.
            job.refresh_from_db()
            result = audio.run(job)
            count += 1
            self.stdout.write(f"{result.id}: {result.kind} {result.status}")
            if options["once"]:
                break
        self.stdout.write(self.style.SUCCESS(f"Processed {count} audio job(s)."))
