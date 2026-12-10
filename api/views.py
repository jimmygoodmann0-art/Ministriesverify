import base64
import binascii
import io
import json
import uuid

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.http import FileResponse, JsonResponse
from django.urls import reverse
from PIL import Image

from documents.imaging import normalize_photo
from documents.models import Document, DocumentType
from documents.signing import verify_url
from portal.forms import DocumentForm
from portal.models import AuditLog
from .auth import api_endpoint, err

MAX_PHOTO = 3 * 1024 * 1024


def _audit(key, action, doc, detail=""):
    AuditLog.objects.create(user=key.service_user, action=action, document=doc,
                            detail=f"API key {key.prefix}... {detail}".strip()[:300])


def _doc_json(request, doc):
    out = {
        "id": str(doc.public_id),
        "status": doc.effective_status,
        "doc_type": doc.doc_type.name,
        "holder_name": doc.holder_name,
        "external_ref": doc.external_ref,
        "issued_at": doc.issued_at.isoformat() if doc.issued_at else None,
        "expires_at": doc.expires_at.isoformat() if doc.expires_at else None,
        "verify_url": verify_url(doc) if doc.status == Document.Status.ACTIVE else None,
        "pdf_url": None,
    }
    if doc.issued_file:
        out["pdf_url"] = request.build_absolute_uri(reverse("api:pdf", args=[doc.public_id]))
    return out


def _body(request):
    try:
        body = json.loads(request.body or b"{}")
    except ValueError:
        return None
    return body if isinstance(body, dict) else None


def _photo(b64):
    if b64.startswith("data:") and "," in b64:
        b64 = b64.split(",", 1)[1]
    raw = base64.b64decode(b64, validate=True)
    if len(raw) > MAX_PHOTO:
        raise ValueError("Photo must be under 3 MB.")
    img = Image.open(io.BytesIO(raw))
    img.verify()
    fmt = (img.format or "").lower()
    if fmt not in ("jpeg", "png", "webp"):
        raise ValueError("Photo must be JPEG, PNG or WebP.")
    return normalize_photo(raw)


@api_endpoint("GET")
def document_types(request):
    types = DocumentType.objects.filter(ministry=request.api_key.ministry).order_by("name")
    return JsonResponse({"document_types": [
        {"id": t.pk, "name": t.name, "layout": t.layout, "fields": t.fields_schema,
         "validity_days": t.validity_days} for t in types]})


@api_endpoint("POST")
def create_document(request):
    key = request.api_key
    body = _body(request)
    if body is None:
        return err(400, "invalid_json", "Body must be a JSON object.")

    ref = str(body.get("external_ref", "")).strip()[:100]
    if ref:  # idempotent: the same external_ref returns the existing document
        existing = (Document.objects.select_related("doc_type", "ministry")
                    .filter(ministry=key.ministry, external_ref=ref).first())
        if existing:
            return JsonResponse(_doc_json(request, existing), status=200)

    types = DocumentType.objects.filter(ministry=key.ministry)
    ident = body.get("doc_type")
    dt = (types.filter(pk=ident).first() if isinstance(ident, int) else types.filter(name=ident).first())
    if dt is None:
        return err(400, "unknown_doc_type", "doc_type must be the name or id of one of your document types. "
                                           "See GET /api/v1/document-types/.")

    data = body.get("data", {})
    if not isinstance(data, dict):
        return err(400, "invalid_data", "'data' must be an object.")
    unknown = set(data) - set((dt.fields_schema or {}).keys())
    if unknown:
        return err(400, "unknown_fields", f"Not defined for this document type: {', '.join(sorted(unknown))}")

    form = DocumentForm(dt, {"holder_name": body.get("holder_name", ""),
                             **{f"x_{k}": v for k, v in data.items()}})
    if not form.is_valid():
        problems = {f.removeprefix("x_"): e[0] for f, e in form.errors.items()}
        return JsonResponse({"error": "validation_failed", "fields": problems}, status=422)

    photo = None
    if body.get("photo_base64"):
        try:
            photo = _photo(str(body["photo_base64"]))
        except (binascii.Error, ValueError, OSError) as e:
            return err(422, "invalid_photo", str(e) if isinstance(e, ValueError) else "Not a valid image.")

    with transaction.atomic():
        doc = Document(ministry=key.ministry, doc_type=dt, created_by=key.service_user,
                       holder_name=form.cleaned_data["holder_name"], data=form.build_data(),
                       external_ref=ref)
        if photo:
            doc.photo = photo
        doc.save()
        _audit(key, "created", doc)
        if key.auto_approve:
            try:
                doc.approve(key.service_user, allow_self=True)
            except ValidationError as e:
                return err(500, "approval_failed", e.messages[0])
            _audit(key, "approved", doc, "(auto-approve)")
    return JsonResponse(_doc_json(request, doc), status=201)


def _get(request, public_id):
    return (Document.objects.select_related("doc_type", "ministry")
            .filter(ministry=request.api_key.ministry, public_id=public_id).first())


@api_endpoint("GET")
def document_detail(request, public_id):
    doc = _get(request, public_id)
    if doc is None:
        return err(404, "not_found")
    return JsonResponse(_doc_json(request, doc))


@api_endpoint("GET")
def document_pdf(request, public_id):
    doc = _get(request, public_id)
    if doc is None or not doc.issued_file:
        return err(404, "not_found", "Unknown document, or it has not been approved yet.")
    _audit(request.api_key, "downloaded", doc)
    return FileResponse(doc.issued_file.open("rb"), as_attachment=True,
                        filename=doc.issued_file.name.split("/")[-1], content_type="application/pdf")


@api_endpoint("POST")
def document_revoke(request, public_id):
    key = request.api_key
    if not key.can_revoke:
        return err(403, "forbidden", "This API key is not allowed to revoke documents.")
    doc = _get(request, public_id)
    if doc is None:
        return err(404, "not_found")
    body = _body(request) or {}
    reason = str(body.get("reason", "")).strip()
    if not reason:
        return err(422, "reason_required", "Send {\"reason\": \"...\"}.")
    if doc.status != Document.Status.ACTIVE:
        return err(409, "not_active", f"Document is {doc.effective_status}.")
    with transaction.atomic():
        doc.revoke(key.service_user, reason)
        _audit(key, "revoked", doc, reason)
    return JsonResponse(_doc_json(request, doc))


@api_endpoint("GET", stats=True)
def statistics(request):
    """Anonymous totals for the key's organisation: no names, numbers or other personal data.
    Query: ?from=YYYY-MM-DD&to=YYYY-MM-DD (default: the last 12 months)."""
    from datetime import timedelta
    from django.db.models import Count
    from django.db.models.functions import TruncMonth
    from django.utils import timezone
    from django.utils.dateparse import parse_date
    from verify.models import ScanLog

    ministry = request.api_key.ministry
    now = timezone.now()
    d_to = parse_date(request.GET.get("to", "") or "") or now.date()
    d_from = parse_date(request.GET.get("from", "") or "") or (d_to - timedelta(days=365))
    if d_from > d_to or (d_to - d_from).days > 3660:
        return err(400, "bad_period", "Use from <= to, at most 10 years.")
    start = timezone.make_aware(timezone.datetime.combine(d_from, timezone.datetime.min.time()))
    end = timezone.make_aware(timezone.datetime.combine(d_to + timedelta(days=1), timezone.datetime.min.time()))
    issued = Document.objects.filter(ministry=ministry, issued_at__gte=start, issued_at__lt=end).exclude(
        status=Document.Status.DRAFT)
    checks = ScanLog.objects.filter(document__ministry=ministry, scanned_at__gte=start, scanned_at__lt=end)
    month = lambda qs, f: [{"month": r["m"].strftime("%Y-%m"), "count": r["n"]}  # noqa: E731
                           for r in qs.annotate(m=TruncMonth(f)).values("m").annotate(n=Count("id")).order_by("m")]
    return JsonResponse({
        "organisation": ministry.name,
        "period": {"from": d_from.isoformat(), "to": d_to.isoformat()},
        "issued": {
            "total": issued.count(),
            "revoked": issued.filter(status=Document.Status.REVOKED).count(),
            "by_type": [{"document_type": r["doc_type__name"], "count": r["n"]}
                        for r in issued.values("doc_type__name").annotate(n=Count("id")).order_by("-n")],
            "by_month": month(issued, "issued_at"),
        },
        "checks": {"total": checks.count(),
                   "valid": checks.filter(result=ScanLog.Result.VALID).count(),
                   "by_month": month(checks, "scanned_at")},
    })
