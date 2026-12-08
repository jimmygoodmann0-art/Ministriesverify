import io
import zipfile

from django.contrib import admin, messages
from django.http import FileResponse, HttpResponse
from django.core.exceptions import ValidationError

from ministries.models import Membership
from .models import Document, DocumentType, Revocation
from .signing import verify_url


def _ministry_ids(user, roles=None):
    qs = Membership.objects.filter(user=user)
    if roles:
        qs = qs.filter(role__in=roles)
    return list(qs.values_list("ministry_id", flat=True))


class MinistryScopedAdmin(admin.ModelAdmin):
    """Staff only see and edit their own ministry's records."""

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if request.user.is_superuser:
            return qs
        return qs.filter(ministry_id__in=_ministry_ids(request.user))

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if not request.user.is_superuser:
            ids = _ministry_ids(request.user)
            if db_field.name == "ministry":
                kwargs["queryset"] = db_field.remote_field.model.objects.filter(pk__in=ids)
            elif db_field.name == "doc_type":
                kwargs["queryset"] = DocumentType.objects.filter(ministry_id__in=ids)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


@admin.register(DocumentType)
class DocumentTypeAdmin(MinistryScopedAdmin):
    list_display = ("name", "ministry", "validity_days")


@admin.register(Document)
class DocumentAdmin(MinistryScopedAdmin):
    list_display = ("holder_name", "doc_type", "ministry", "status", "issued_at", "expires_at")
    list_filter = ("ministry", "status", "doc_type")
    search_fields = ("holder_name",)
    readonly_fields = ("public_id", "status", "issued_at", "expires_at",
                       "created_by", "approved_by", "verification_link")
    actions = ["approve_selected", "download_pdfs", "revoke_selected"]

    @admin.display(description="Verification link")
    def verification_link(self, obj):
        return verify_url(obj) if obj.pk and obj.status == Document.Status.ACTIVE else "-"

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)

    @admin.action(description="Approve and issue selected drafts")
    def approve_selected(self, request, queryset):
        allowed = _ministry_ids(request.user, ["approver", "admin"])
        for doc in queryset:
            if not request.user.is_superuser and doc.ministry_id not in allowed:
                self.message_user(request, f"No approver rights for {doc}.", messages.ERROR)
                continue
            try:
                doc.approve(request.user)
            except ValidationError as e:
                self.message_user(request, f"{doc}: {e.messages[0]}", messages.ERROR)

    @admin.action(description="Download issued PDF(s)")
    def download_pdfs(self, request, queryset):
        docs = [d for d in queryset if d.issued_file]
        if not docs:
            self.message_user(request, "Nothing to download: only approved documents have a PDF.", messages.WARNING)
            return None
        if len(docs) == 1:
            d = docs[0]
            return FileResponse(d.issued_file.open("rb"), as_attachment=True,
                                filename=d.issued_file.name.split("/")[-1])
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for d in docs:
                with d.issued_file.open("rb") as f:
                    z.writestr(d.issued_file.name.split("/")[-1], f.read())
        resp = HttpResponse(buf.getvalue(), content_type="application/zip")
        resp["Content-Disposition"] = 'attachment; filename="documents.zip"'
        return resp

    @admin.action(description="Revoke selected documents")
    def revoke_selected(self, request, queryset):
        allowed = _ministry_ids(request.user, ["admin"])
        for doc in queryset:
            if not request.user.is_superuser and doc.ministry_id not in allowed:
                self.message_user(request, f"Only ministry admins can revoke {doc}.", messages.ERROR)
                continue
            doc.revoke(request.user, "Revoked via admin")


admin.site.register(Revocation)
