import os
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from ministries.models import Ministry


def photo_path(instance, filename):
    ext = os.path.splitext(filename)[1].lower()[:5]
    return f"photos/{uuid.uuid4().hex}{ext}"


class DocumentType(models.Model):
    ministry = models.ForeignKey(Ministry, on_delete=models.CASCADE, related_name="document_types")
    name = models.CharField(max_length=150)  # e.g. "National ID", "Business Permit"
    fields_schema = models.JSONField(default=dict, blank=True,
                                     help_text="Extra fields this type needs, e.g. {'plot_no': 'text'}")
    validity_days = models.PositiveIntegerField(null=True, blank=True,
                                                help_text="Blank = never expires")
    layout_config = models.JSONField(default=dict, blank=True,
                                     help_text="Look of the card/letter. Edited in Portal > Design.")
    layout = models.CharField(max_length=12, default="card",
                              choices=[("card", "ID card (2 sides)"), ("letter", "Letter (A4 portrait)"),
                                       ("certificate", "Certificate (A4 landscape, framed)")])
    number_format = models.CharField(max_length=60, blank=True,
                                     help_text="Automatic registration number, e.g. GRW-BD-{year}-{seq:06d}. "
                                               "Blank = no number. The counter restarts every year.")
    body_template = models.TextField(blank=True,
                                     help_text="Letter text. Use {holder_name} and any key from the document data, e.g. {plot_no}.")

    class Meta:
        unique_together = ("ministry", "name")

    def __str__(self):
        return f"{self.ministry.name}: {self.name}"

    def field_items(self):
        """[(key, spec)] in display order. PostgreSQL JSONB does not keep key order, so the order is stored in
        layout_config["field_order"]; keys not listed follow in the order found."""
        schema = self.fields_schema or {}
        order = (self.layout_config or {}).get("field_order") or []
        keys = [k for k in order if k in schema] + [k for k in schema if k not in order]
        return [(k, schema[k]) for k in keys]


class Document(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft (awaiting approval)"
        ACTIVE = "active", "Active"
        REVOKED = "revoked", "Revoked"
        SUPERSEDED = "superseded", "Replaced by a newer version"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    ministry = models.ForeignKey(Ministry, on_delete=models.PROTECT, related_name="documents")
    doc_type = models.ForeignKey(DocumentType, on_delete=models.PROTECT)
    holder_name = models.CharField(max_length=200)
    data = models.JSONField(default=dict, blank=True)
    replaces = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="replacements",
                                 help_text="Older document this one replaces (reissue / renewal)")
    is_legacy = models.BooleanField(default=False, help_text="Existing paper document registered with a QR sticker")
    legacy_scan = models.FileField(upload_to="legacy/", blank=True, help_text="Optional scan of the original paper (private)")
    serial_number = models.CharField(max_length=60, null=True, blank=True, editable=False,
                                     help_text="Registration number assigned at approval")
    short_code = models.CharField(max_length=14, unique=True, null=True, blank=True, editable=False)
    external_ref = models.CharField(max_length=100, blank=True,
                                    help_text="Reference from the ministry's own system (used to avoid duplicates)")
    photo = models.ImageField(upload_to=photo_path, blank=True)
    issued_file = models.FileField(upload_to="issued/", blank=True)
    file_hash = models.CharField(max_length=64, blank=True, db_index=True,
                                 help_text="SHA-256 of the issued PDF")

    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    issued_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                    on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["ministry", "status"])]
        constraints = [
            models.UniqueConstraint(fields=["ministry", "external_ref"], condition=~models.Q(external_ref=""),
                                    name="unique_external_ref_per_ministry"),
            models.UniqueConstraint(fields=["ministry", "serial_number"], condition=models.Q(serial_number__isnull=False),
                                    name="unique_serial_per_ministry"),
        ]

    def __str__(self):
        return f"{self.doc_type.name} - {self.holder_name}"

    def clean(self):
        if self.doc_type_id and self.doc_type.ministry_id != self.ministry_id:
            raise ValidationError("Document type belongs to a different ministry.")

    @property
    def effective_status(self) -> str:
        """VALID / EXPIRED / REVOKED, computed live (expiry is never stale)."""
        if self.status == self.Status.REVOKED:
            return "REVOKED"
        if self.status == self.Status.SUPERSEDED:
            return "SUPERSEDED"
        if self.status != self.Status.ACTIVE:
            return "NOT_ISSUED"
        if self.expires_at and self.expires_at < timezone.now():
            return "EXPIRED"
        return "VALID"

    def approve(self, approver, allow_self=False):
        """Second step of two-person issuing."""
        if self.status != self.Status.DRAFT:
            raise ValidationError("Only drafts can be approved.")
        if approver.pk == self.created_by_id and not allow_self:
            raise ValidationError("The approver must be a different person than the issuer.")
        now = timezone.now()
        self.approved_by = approver
        if self.is_legacy and self.issued_at:
            # registered paper keeps its ORIGINAL dates
            if not self.expires_at and self.doc_type.validity_days:
                self.expires_at = self.issued_at + timedelta(days=self.doc_type.validity_days)
        else:
            self.issued_at = now
            if self.doc_type.validity_days:
                self.expires_at = now + timedelta(days=self.doc_type.validity_days)
        self.status = self.Status.ACTIVE
        from django.db import transaction
        from .render import attach_pdf
        from .signing import short_code_for
        if not self.short_code:
            self.short_code = short_code_for(self.public_id)
        with transaction.atomic():
            if self.doc_type.number_format and not self.serial_number:
                year = (self.issued_at or now).year
                seq, _ = NumberSequence.objects.select_for_update().get_or_create(doc_type=self.doc_type, year=year)
                seq.last += 1
                seq.save(update_fields=["last"])
                try:
                    self.serial_number = self.doc_type.number_format.format(year=year, seq=seq.last)
                except (KeyError, IndexError, ValueError):
                    self.serial_number = f"{year}-{seq.last:06d}"
            self.save()
            old = self.replaces
            superseded = old is not None and old.status == self.Status.ACTIVE
            if superseded:
                old.status = self.Status.SUPERSEDED  # the old card now says "replaced by a newer version"
                old.save(update_fields=["status"])
            attach_pdf(self)  # renders the PDF with the QR and stores its SHA-256
            from api.webhooks import emit
            emit("document.issued", self)
            if superseded:
                emit("document.superseded", old)

    def revoke(self, by, reason: str):
        if self.status == self.Status.REVOKED:
            return
        self.status = self.Status.REVOKED
        self.save(update_fields=["status"])
        Revocation.objects.create(document=self, revoked_by=by, reason=reason)
        from api.webhooks import emit
        emit("document.revoked", self, {"reason": reason})


class Revocation(models.Model):
    document = models.OneToOneField(Document, on_delete=models.CASCADE, related_name="revocation")
    revoked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    reason = models.TextField()
    revoked_at = models.DateTimeField(auto_now_add=True)


class StoredFile(models.Model):
    """File bytes kept in the database (used when FILE_STORAGE=database)."""
    name = models.CharField(max_length=255, unique=True)
    data = models.BinaryField()
    size = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class SigningIdentity(models.Model):
    """Certificate used to digitally sign issued PDFs. The private key is stored encrypted."""
    name = models.CharField(max_length=50, unique=True, default="default")
    encrypted = models.BinaryField()
    certificate_pem = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class NumberSequence(models.Model):
    """Last registration number used for a document type in a given year."""
    doc_type = models.ForeignKey(DocumentType, on_delete=models.CASCADE, related_name="sequences")
    year = models.PositiveSmallIntegerField()
    last = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = ("doc_type", "year")
