import hashlib

from django.conf import settings
from django.db import models
from ministries.models import Ministry


def hash_key(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


class ApiKey(models.Model):
    """One key per integration. Only the SHA-256 of the key is stored."""
    ministry = models.ForeignKey(Ministry, on_delete=models.CASCADE, related_name="api_keys")
    name = models.CharField(max_length=100, help_text="Which system uses this key, e.g. 'Land registry server'")
    prefix = models.CharField(max_length=12, editable=False)
    key_hash = models.CharField(max_length=64, unique=True, editable=False)
    service_user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, editable=False,
                                     on_delete=models.PROTECT, related_name="+")
    auto_approve = models.BooleanField(
        default=False, help_text="Documents issued by this key become VALID immediately, "
                                 "skipping the second-person approval. Only for trusted systems.")
    can_revoke = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True, editable=False)

    def __str__(self):
        return f"{self.name} ({self.ministry.name}) {self.prefix}..."


class Webhook(models.Model):
    """Ministry endpoint that is called when something happens to its documents."""
    ministry = models.ForeignKey(Ministry, on_delete=models.CASCADE, related_name="webhooks")
    name = models.CharField(max_length=100)
    url = models.URLField(max_length=300, help_text="Must be https and reachable from the internet")
    secret = models.CharField(max_length=64, editable=False)
    events = models.JSONField(default=list, blank=True,
                              help_text="Leave empty for all. Options: document.issued, document.revoked, "
                                        "document.superseded, report.created")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} ({self.ministry.name})"


class WebhookDelivery(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending"
        OK = "ok"
        FAILED = "failed"

    webhook = models.ForeignKey(Webhook, on_delete=models.CASCADE, related_name="deliveries")
    event = models.CharField(max_length=40)
    payload = models.JSONField()
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.PENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    last_status_code = models.PositiveSmallIntegerField(null=True, blank=True)
    last_error = models.CharField(max_length=250, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    delivered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
