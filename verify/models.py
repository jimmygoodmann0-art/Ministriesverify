from django.conf import settings
from django.db import models
from documents.models import Document


class ScanLog(models.Model):
    class Result(models.TextChoices):
        VALID = "VALID"
        EXPIRED = "EXPIRED"
        REVOKED = "REVOKED"
        SUPERSEDED = "SUPERSEDED"
        NOT_FOUND = "NOT_FOUND"
        BAD_SIGNATURE = "BAD_SIGNATURE"

    @property
    def result_label(self):
        from documents.labels import status_label
        return status_label(self.result)

    document = models.ForeignKey(Document, null=True, blank=True, on_delete=models.SET_NULL, related_name="scans")
    result = models.CharField(max_length=15, choices=Result.choices)
    scanned_at = models.DateTimeField(auto_now_add=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)

    class Meta:
        indexes = [models.Index(fields=["-scanned_at"])]


class Report(models.Model):
    """A member of the public flagged a document as suspicious."""
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        CLOSED = "closed", "Reviewed"

    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="reports")
    reason = models.TextField(max_length=1000)
    contact = models.CharField(max_length=150, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=6, choices=Status.choices, default=Status.OPEN)
    handled_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    handled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
