"""Annotation de textes, data passées (skip), renvoi au reviewer / réaffectation par l'admin."""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def backfill_first_annotator(apps, schema_editor):
    """Les images déjà annotées : leur annotateur actuel est celui de la 1re soumission."""
    Assignment = apps.get_model("core", "Assignment")
    Assignment.objects.filter(annotated_at__isnull=False, first_annotator__isnull=True).update(first_annotator=models.F("annotator"))


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="project",
            name="data_type",
            field=models.CharField(choices=[("image", "Images"), ("text", "Texte"), ("audio", "Audio")], default="image", max_length=10, verbose_name="type de data"),
        ),
        migrations.AlterField(
            model_name="image",
            name="file",
            field=models.ImageField(blank=True, height_field="height", upload_to="images/%Y/%m", width_field="width"),
        ),
        migrations.AddField(
            model_name="image",
            name="text",
            field=models.TextField(blank=True, verbose_name="texte à annoter"),
        ),
        migrations.AddField(
            model_name="assignment",
            name="first_annotator",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="first_assignments", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name="assignment",
            name="skipped",
            field=models.BooleanField(default=False, verbose_name="passée (skip)"),
        ),
        migrations.AddField(
            model_name="assignment",
            name="skip_count",
            field=models.PositiveIntegerField(default=0, verbose_name="nombre de skips"),
        ),
        migrations.AddField(
            model_name="assignment",
            name="skipped_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="assignment",
            name="fix_by",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="to_fix", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name="assignment",
            name="fix_reason",
            field=models.CharField(blank=True, max_length=10),
        ),
        migrations.AddField(
            model_name="assignment",
            name="fixed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.RunPython(backfill_first_annotator, migrations.RunPython.noop),
    ]
