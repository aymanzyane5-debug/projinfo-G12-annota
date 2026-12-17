"""Type d'annotation d'un projet : repérer (boîtes / mots) ou classer (un label par data)."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0002_text_skip_dispatch"),
    ]

    operations = [
        migrations.AddField(
            model_name="project",
            name="task",
            field=models.CharField(choices=[("detect", "Repérer (boîtes / mots)"), ("classify", "Classer (un label par data)")], default="detect", max_length=10, verbose_name="type d'annotation"),
        ),
    ]
