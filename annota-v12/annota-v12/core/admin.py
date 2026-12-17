from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from . import models


@admin.register(models.User)
class AnnotaUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (("Annota", {"fields": ("role", "phone", "decision")}),)
    add_fieldsets = UserAdmin.add_fieldsets + (("Annota", {"fields": ("role", "first_name", "last_name", "email")}),)
    list_display = ("username", "first_name", "last_name", "role", "decision", "is_active")
    list_filter = ("role", "decision")


admin.site.register([models.Project, models.ProjectMember, models.Image, models.AudioFile, models.AudioTranscription,
                     models.AudioSpeaker, models.AudioSegment, models.TranscriptionJob, models.Assignment,
                     models.ReviewTask, models.Notification, models.AuditLog])
