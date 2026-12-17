from django.contrib.auth.models import AbstractUser, UserManager
from django.db import models


class AnnotaUserManager(UserManager):
    def create_superuser(self, username, email=None, password=None, **extra):
        extra.setdefault("role", "admin")
        return super().create_superuser(username, email, password, **extra)


class User(AbstractUser):
    ADMIN, ANNOTATOR, REVIEWER = "admin", "annotator", "reviewer"
    ROLES = [(ADMIN, "Administrateur"), (ANNOTATOR, "Annotateur"), (REVIEWER, "Reviewer")]
    DECISIONS = [("pending", "En attente"), ("valid", "Continue avec nous"), ("rejected", "Rejeté")]

    role = models.CharField("rôle", max_length=10, choices=ROLES, default=ANNOTATOR)
    objects = AnnotaUserManager()
    phone = models.CharField("téléphone", max_length=30, blank=True)
    decision = models.CharField("décision de l'admin", max_length=10, choices=DECISIONS, default="pending")

    @property
    def is_manager(self):
        return self.role == self.ADMIN or self.is_superuser

    @property
    def ui_role(self):
        return "admin" if self.is_manager else self.role

    @property
    def display_name(self):
        return self.get_full_name() or self.username


class Project(models.Model):
    STATES = [("active", "Active"), ("paused", "Paused"), ("archived", "Archived")]
    IMAGE, TEXT, AUDIO = "image", "text", "audio"
    DATA_TYPES = [(IMAGE, "Images"), (TEXT, "Texte"), (AUDIO, "Audio")]

    DETECT, CLASSIFY, POLYGON, KEYPOINT, MULTILABEL, TRANSCRIBE, TIMESTAMP = "detect", "classify", "polygon", "keypoint", "multilabel", "transcribe", "timestamp"
    TASKS = [(DETECT, "Repérer (boîtes / mots)"), (CLASSIFY, "Classer (un label par data)"), (POLYGON, "Segmenter (polygones)"),
             (KEYPOINT, "Pointer (points clés)"), (MULTILABEL, "Étiqueter (plusieurs labels par data)"),
             (TRANSCRIBE, "Transcrire / décrire (texte libre)"), (TIMESTAMP, "Balises temporelles (audio)")]
    TASKS_BY_TYPE = {IMAGE: (DETECT, POLYGON, KEYPOINT, CLASSIFY, MULTILABEL, TRANSCRIBE), TEXT: (DETECT, CLASSIFY, MULTILABEL, TRANSCRIBE),
                     AUDIO: (CLASSIFY, MULTILABEL, TRANSCRIBE, TIMESTAMP)}
    ANNOTATE, TRACK = "annotate", "track"
    MODES = [(ANNOTATE, "Annotation dans Annota"), (TRACK, "Suivi seul (travail fait dans un autre outil)")]

    name = models.CharField("nom", max_length=120)
    task = models.CharField("type d'annotation", max_length=10, choices=TASKS, default=DETECT)
    data_type = models.CharField("type de data", max_length=10, choices=DATA_TYPES, default=IMAGE)
    client = models.CharField(max_length=120, blank=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    labels = models.TextField("classes à annoter (une par ligne)")
    instructions = models.TextField("consignes d'annotation", blank=True)
    review_every = models.PositiveIntegerField("envoi au reviewer toutes les N images (0 = sans revue)", default=6)
    mode = models.CharField("mode de travail", max_length=10, choices=MODES, default=ANNOTATE)
    target_items = models.PositiveIntegerField("volume cible (mode suivi)", default=0)
    daily_target = models.PositiveIntegerField("objectif de data par jour et par annotateur", default=0)
    daily_hours = models.DecimalField("objectif d'heures par jour", max_digits=4, decimal_places=2, default=0)
    # consensus : une partie des data est annotée par plusieurs annotateurs, l'admin valide ou non selon le taux d'accord
    consensus = models.BooleanField("consensus activé", default=False)
    consensus_annotators = models.PositiveSmallIntegerField("annotateurs par data en consensus", default=3)
    consensus_percent = models.PositiveSmallIntegerField("part des data soumises au consensus (%)", default=100)
    consensus_threshold = models.PositiveSmallIntegerField("seuil de ressemblance de deux annotations (%)", default=50)
    consensus_min = models.PositiveSmallIntegerField("consensus minimal conseillé pour valider (%)", default=66)
    state = models.CharField(max_length=10, choices=STATES, default="active")
    annotators = models.ManyToManyField(User, through="ProjectMember", through_fields=("project", "annotator"), related_name="projects")
    reviewers = models.ManyToManyField(User, related_name="reviewing_projects", blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="created_projects")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return self.name

    @property
    def label_list(self):
        return [l.strip() for l in self.labels.splitlines() if l.strip()]


class ProjectMember(models.Model):
    """Un annotateur d'un projet et le reviewer qui contrôle son travail dans ce projet."""
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="members")
    annotator = models.ForeignKey(User, on_delete=models.CASCADE, related_name="memberships")
    reviewer = models.ForeignKey(User, on_delete=models.PROTECT, related_name="supervised")

    class Meta:
        unique_together = ("project", "annotator")
        ordering = ["id"]


class Image(models.Model):
    """Une « data » à annoter : une image (fichier) ou un texte (champ `text`). Le nom est historique."""
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="images")
    file = models.FileField(upload_to="images/%Y/%m", blank=True)
    text = models.TextField("texte à annoter", blank=True)
    width = models.PositiveIntegerField(default=0)
    height = models.PositiveIntegerField(default=0)
    original_name = models.CharField(max_length=255)
    sha1 = models.CharField(max_length=40, blank=True, db_index=True)  # détection des doublons
    is_golden = models.BooleanField(default=False)
    # image : [{"label": "voiture", "x": 0.1, "y": 0.2, "w": 0.3, "h": 0.2}] — coordonnées normalisées (0–1)
    # texte : [{"label": "Offensive", "start": 12, "end": 18}] — positions en unités UTF-16 (comme JavaScript)
    golden_boxes = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["id"]


class AudioFile(models.Model):
    """Métadonnées audio associées à une data ``Image`` historique.

    Conserver la data générique évite une seconde chaîne d'affectation et garde
    les droits, exports et journaux existants applicables aux fichiers audio.
    """
    image = models.OneToOneField(Image, on_delete=models.CASCADE, related_name="audio")
    duration = models.DecimalField("durée (secondes)", max_digits=12, decimal_places=3, default=0)
    content_type = models.CharField(max_length=80, blank=True)
    size = models.PositiveBigIntegerField(default=0)
    waveform = models.JSONField(default=list, blank=True)  # pics normalisés, optionnels
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["duration"])]


class AudioTranscription(models.Model):
    PENDING, READY, FAILED = "pending", "ready", "failed"
    STATES = [(PENDING, "En attente"), (READY, "Prête"), (FAILED, "Échec")]
    audio = models.OneToOneField(AudioFile, on_delete=models.CASCADE, related_name="transcription")
    raw_text = models.TextField(blank=True)
    corrected_text = models.TextField(blank=True)
    language = models.CharField(max_length=16, blank=True)
    detected_language = models.CharField(max_length=16, blank=True)
    engine = models.CharField(max_length=40, blank=True)
    status = models.CharField(max_length=10, choices=STATES, default=PENDING)
    error = models.CharField(max_length=500, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class AudioSpeaker(models.Model):
    audio = models.ForeignKey(AudioFile, on_delete=models.CASCADE, related_name="speakers")
    name = models.CharField(max_length=80)
    external_id = models.CharField(max_length=160, blank=True)

    class Meta:
        ordering = ["id"]
        unique_together = ("audio", "name")


class AudioSegment(models.Model):
    transcription = models.ForeignKey(AudioTranscription, on_delete=models.CASCADE, related_name="segments")
    order = models.PositiveIntegerField(default=0)
    start = models.DecimalField(max_digits=12, decimal_places=3)
    end = models.DecimalField(max_digits=12, decimal_places=3)
    text = models.TextField(blank=True)
    speaker = models.ForeignKey(AudioSpeaker, null=True, blank=True, on_delete=models.SET_NULL, related_name="segments")
    validated = models.BooleanField(default=False)
    updated_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["order", "id"]
        indexes = [models.Index(fields=["transcription", "order"])]


class TranscriptionJob(models.Model):
    TRANSCRIBE, DIARIZE = "transcribe", "diarize"
    QUEUED, RUNNING, DONE, FAILED = "queued", "running", "done", "failed"
    KINDS = [(TRANSCRIBE, "Transcription"), (DIARIZE, "Diarisation")]
    STATES = [(QUEUED, "En attente"), (RUNNING, "En cours"), (DONE, "Terminé"), (FAILED, "Échec")]
    audio = models.ForeignKey(AudioFile, on_delete=models.CASCADE, related_name="jobs")
    kind = models.CharField(max_length=12, choices=KINDS)
    language = models.CharField(max_length=16, blank=True)
    status = models.CharField(max_length=10, choices=STATES, default=QUEUED)
    error = models.CharField(max_length=500, blank=True)
    requested_by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="audio_jobs")
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["status", "kind", "created_at"])]


class ConsensusItem(models.Model):
    """Une data annotée par plusieurs annotateurs : le taux d'accord (consensus) est calculé quand tous ont soumis,
    puis l'admin la déclare « validée » ou « non validée » (et, dans ce cas, l'oriente vers un reviewer ou un annotateur)."""
    COLLECTING, PENDING, VALIDATED, REJECTED, TO_REVIEWER, TO_ANNOTATOR = "collecting", "pending", "validated", "rejected", "to_reviewer", "to_annotator"
    STATES = [(COLLECTING, "Annotations en cours"), (PENDING, "En attente de décision"), (VALIDATED, "Validée"), (REJECTED, "Non validée"),
              (TO_REVIEWER, "Envoyée au reviewer"), (TO_ANNOTATOR, "Envoyée à un annotateur")]
    image = models.OneToOneField(Image, on_delete=models.CASCADE, related_name="consensus")
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="consensus_items")
    status = models.CharField(max_length=12, choices=STATES, default=COLLECTING)
    score = models.PositiveSmallIntegerField("consensus (%)", null=True, blank=True)
    detail = models.JSONField(default=dict, blank=True)          # participants, matrice des ressemblances, groupe d'accord
    final_boxes = models.JSONField(default=list, blank=True)     # annotation retenue quand la data est validée
    final_source = models.CharField(max_length=12, blank=True)   # consensus · reviewer · annotator
    decided_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    sent_to = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    computed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        indexes = [models.Index(fields=["project", "status"])]


class Assignment(models.Model):
    """Une image confiée à UN annotateur (répartition) + son annotation (liste de boîtes)."""
    # « principale » = celle qui existe pour chaque data ; en consensus, d'autres annotateurs reçoivent une affectation « supplémentaire »
    image = models.ForeignKey(Image, on_delete=models.CASCADE, related_name="assignment")
    consensus = models.ForeignKey("ConsensusItem", null=True, blank=True, on_delete=models.SET_NULL, related_name="assignments")
    consensus_extra = models.BooleanField("affectation supplémentaire du consensus", default=False)
    annotator = models.ForeignKey(User, on_delete=models.CASCADE, related_name="assignments")
    boxes = models.JSONField(default=list, blank=True)        # annotation courante : boîtes (image) ou mots repérés (texte)
    first_boxes = models.JSONField(default=list, blank=True)  # 1re soumission : sert au score golden
    annotated_at = models.DateTimeField(null=True, blank=True)
    seq = models.PositiveIntegerField("rang d'annotation", null=True, blank=True)
    seconds = models.PositiveIntegerField("temps passé (s)", default=0)
    attempts = models.PositiveIntegerField("nombre de soumissions", default=1)
    rework = models.BooleanField("à corriger", default=False)
    rework_comment = models.TextField(blank=True)
    # annotateur de la 1re soumission : c'est lui que jugent le score golden et le score review, même si l'admin réaffecte l'image ensuite
    first_annotator = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="first_assignments")
    skipped = models.BooleanField("passée (skip)", default=False)
    skip_count = models.PositiveIntegerField("nombre de skips", default=0)
    skipped_at = models.DateTimeField(null=True, blank=True)
    # renvoi par l'admin au reviewer, qui annote / corrige lui-même cette data
    fix_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="to_fix")
    fix_reason = models.CharField(max_length=10, blank=True)  # « skipped » ou « rejected » : pourquoi la data est arrivée chez l'admin
    fixed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["id"]


class ReviewTask(models.Model):
    PENDING, VALID, INVALID = "pending", "valid", "invalid"
    VERDICTS = [(PENDING, "En attente"), (VALID, "Bien annotée"), (INVALID, "Mal annotée")]

    assignment = models.ForeignKey(Assignment, on_delete=models.CASCADE, related_name="reviews")
    reviewer = models.ForeignKey(User, on_delete=models.CASCADE, related_name="review_tasks")
    attempt = models.PositiveIntegerField(default=1)  # 1 = contrôle initial ; ≥2 = re-contrôle après correction
    verdict = models.CharField(max_length=10, choices=VERDICTS, default=PENDING)
    comment = models.TextField(blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["id"]
        unique_together = ("assignment", "attempt")


class Notification(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="notifications")
    text = models.CharField(max_length=300)
    read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class AuditLog(models.Model):
    """Journal d'activité : qui a fait quoi (comptes, projets, exports, décisions…)."""
    user = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="+")
    action = models.CharField(max_length=60)
    detail = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class WorkLog(models.Model):
    """Temps de travail et production d'un annotateur, par jour et par projet.
    · source « app » : temps réellement actif dans l'éditeur (pulsations envoyées toutes les 30 s) ;
    · source « manual » : déclaration journalière (projets en mode suivi seul) + contrôle qualité du reviewer."""
    APP, MANUAL = "app", "manual"
    STATES = [("submitted", "Déclaré"), ("approved", "Approuvé"), ("rejected", "Refusé")]
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="worklogs")
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="worklogs")
    date = models.DateField()
    source = models.CharField(max_length=10, choices=[(APP, "Annota"), (MANUAL, "Déclaré")], default=APP)
    seconds = models.PositiveIntegerField(default=0)
    items = models.PositiveIntegerField("data faites (déclarées)", default=0)
    note = models.CharField(max_length=500, blank=True)
    checked = models.PositiveIntegerField("data contrôlées", default=0)
    correct = models.PositiveIntegerField("data correctes", default=0)
    qc_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    qc_comment = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=10, choices=STATES, default="submitted")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date", "id"]
        unique_together = ("user", "project", "date", "source")
