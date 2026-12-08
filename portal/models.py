from django.conf import settings
from django.db import models
from documents.models import Document


class AuditLog(models.Model):
    """Who did what, and when. Append-only: never edited from the portal."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    action = models.CharField(max_length=30)  # created, edited, approved, revoked, downloaded, deleted
    document = models.ForeignKey(Document, null=True, blank=True, on_delete=models.SET_NULL, related_name="audit")
    detail = models.CharField(max_length=300, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-at"]


class TotpDevice(models.Model):
    """Authenticator-app second factor for a staff account."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="totp")
    secret = models.CharField(max_length=32)
    confirmed = models.BooleanField(default=False)
    last_counter = models.BigIntegerField(default=0)  # blocks re-use of a code
    backup_hashes = models.JSONField(default=list, blank=True)  # SHA-256 of unused one-time recovery codes
    created_at = models.DateTimeField(auto_now_add=True)
