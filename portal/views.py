import io
import uuid
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from PIL import Image
import csv
import datetime as dt_mod
import hmac
import os
import time
import io
import uuid
import zipfile
from collections import Counter
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.conf import settings
from django.db import connection
from django.db.models import Count, Sum
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.csrf import csrf_exempt
from django.db.models.functions import TruncDate, TruncMonth
from urllib.parse import quote
import re
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.decorators import method_decorator
from django.views.decorators.http import require_POST
from django_ratelimit.decorators import ratelimit

from documents.imaging import placeholder_photo_bytes
from documents.models import Document, DocumentType, StoredFile
from documents.duplicates import find_duplicates, signature as duplicate_signature
from documents.labels import labelled_items, status_label
from documents.links import linked_records
from documents.render import build_label_sheet_pdf, build_pdf, build_print_pdf, build_sheet_pdf
from documents.signing import check_code, short_code_for
from ministries.models import Ministry
from verify.models import Report, ScanLog
from documents.signing import verify_url
from .access import has_role, ministry_ids, staff_required, visible_documents
from . import totp
from .forms import DesignForm, DocumentForm, LegacyForm, RevokeForm
from .middleware import required_for
from .backup import make_backup
from documents.payments import build_receipt_pdf, find_payment_reuse, method_name
from .models import AuditLog, TotpDevice
from django.db.models import Q


def _audit(request, action, doc=None, detail=""):
    AuditLog.objects.create(user=request.user, action=action, document=doc, detail=detail[:300],
                            ip=request.META.get("REMOTE_ADDR"))


@method_decorator(ratelimit(key="ip", rate="10/m", method="POST", block=True), name="dispatch")
class PortalLogin(LoginView):
    template_name = "registration/login.html"
    redirect_authenticated_user = True


def awaiting_approval(docs):
    """Drafts an approver can act on: not online applications staff have yet to accept, nor rejected ones."""
    return docs.filter(status=Document.Status.DRAFT).filter(
        Q(data__online_application__isnull=True) | Q(data__online_application="accepted"))


@staff_required
def dashboard(request):
    user = request.user
    docs = visible_documents(user)
    now = timezone.now()
    active = docs.filter(status=Document.Status.ACTIVE)
    stats = {
        "draft": awaiting_approval(docs).count(),
        "active": active.exclude(expires_at__lt=now).count(),
        "expiring": active.filter(expires_at__gte=now, expires_at__lte=now + timedelta(days=30)).count(),
        "revoked": docs.filter(status=Document.Status.REVOKED).count(),
    }
    to_approve = (awaiting_approval(docs).filter(ministry_id__in=ministry_ids(user, "approver"))
                  .order_by("created_at"))
    if not user.is_superuser:  # the same rules as Document.approve
        to_approve = to_approve.exclude(created_by=user).filter(
            Q(data__accepted_by__isnull=True) | ~Q(data__accepted_by=user.pk))
    issuer_docs = docs.filter(ministry_id__in=ministry_ids(user, "issuer"))
    open_reports = Report.objects.filter(document__in=docs.filter(ministry_id__in=ministry_ids(user, "admin")),
                                         status=Report.Status.OPEN)
    todo = [
        (to_approve.count(), "To approve", reverse("portal:doc_list") + "?status=draft"),
        (issuer_docs.filter(status=Document.Status.DRAFT, data__online_application="received").count(),
         "Online applications to check", reverse("portal:applications")),
        (issuer_docs.filter(status=Document.Status.ACTIVE, is_legacy=False, data__printed_at__isnull=True).count(),
         "Certificates to print", reverse("portal:print_queue")),
        (open_reports.count(), "Public reports to review", reverse("portal:reports")),
    ]
    recent_scans = ScanLog.objects.filter(document__in=docs).select_related("document").order_by("-scanned_at")[:8]
    return render(request, "portal/dashboard.html", {
        "stats": stats, "awaiting": to_approve[:10], "todo": [t for t in todo if t[0]],
        "recent": docs.order_by("-created_at")[:8],
        "recent_scans": recent_scans, "can_issue": bool(ministry_ids(user, "issuer")),
    })


SEARCH_KEYS = ("registration_no", "id_number", "tracking_no", "paper_serial", "receipt_no", "payment_ref")


def _search(docs, q):
    """Holder name, certificate number, short code, the ministry's own reference, or phone number."""
    match = Q(holder_name__icontains=q) | Q(external_ref__icontains=q) | Q(short_code__icontains=q)
    for key in SEARCH_KEYS:
        match |= Q(**{f"data__{key}__icontains": q})
    compact = re.sub(r"[^A-Za-z0-9]", "", q).upper()
    if len(compact) == 12:  # a short code typed without its dashes
        match |= Q(short_code="-".join((compact[:4], compact[4:8], compact[8:])))
    if re.fullmatch(r"[\d\s()+.-]+", q):
        digits = re.sub(r"\D", "", q).lstrip("0")
        if len(digits) >= 5:  # phone numbers are stored as typed, so allow any spacing between the digits
            match |= Q(data__contact_phone__iregex=r"\D*".join(digits))
    return docs.filter(match)


@staff_required
def doc_list(request):
    visible = visible_documents(request.user)
    docs = visible.order_by("-created_at")
    q = request.GET.get("q", "").strip()[:100]
    status = request.GET.get("status", "")
    now = timezone.now()
    if q:
        docs = _search(docs, q)
    if status == "draft":
        docs = awaiting_approval(docs)
    elif status == "expired":
        docs = docs.filter(status=Document.Status.ACTIVE, expires_at__lt=now)
    elif status == "active":
        docs = docs.filter(status=Document.Status.ACTIVE).exclude(expires_at__lt=now)
    elif status == "expiring":
        docs = docs.filter(status=Document.Status.ACTIVE, expires_at__gte=now,
                           expires_at__lte=now + timedelta(days=30))
    elif status in ("revoked", "superseded"):
        docs = docs.filter(status=status)

    orgs = Ministry.objects.filter(pk__in=ministry_ids(request.user)).order_by("name")
    types = DocumentType.objects.filter(ministry__in=orgs).select_related("ministry").order_by("ministry__name", "name")
    org, dt = request.GET.get("org", ""), request.GET.get("type", "")
    if org.isdigit():
        docs = docs.filter(ministry_id=int(org))
    if dt.isdigit():
        docs = docs.filter(doc_type_id=int(dt))
    dates = {}
    for name, lookup in (("from", "created_at__date__gte"), ("to", "created_at__date__lte")):
        try:
            day = parse_date(request.GET.get(name, ""))
        except ValueError:  # e.g. 2026-02-31
            day = None
        dates[name] = day.isoformat() if day else ""
        if day:
            docs = docs.filter(**{lookup: day})

    page = Paginator(docs, 25).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    narrowed = bool(org or dt or dates["from"] or dates["to"])
    return render(request, "portal/doc_list.html", {
        "page": page, "q": q, "status": status, "qs": params.urlencode(), "orgs": orgs, "types": types,
        "org": org, "type": dt, "date_from": dates["from"], "date_to": dates["to"], "narrowed": narrowed,
        "filtered": narrowed or bool(q or status), "many_orgs": len(orgs) > 1,
        "can_approve": bool(ministry_ids(request.user, "approver")),
    })


def _payment_blocked(form, exclude_ids=()):
    """True (and an error on the form) when the mobile-money transaction ID was already used on another document."""
    other = find_payment_reuse(form.build_data(), exclude_ids)
    if other is None:
        return False
    form.add_error(None, f"This transaction ID is already recorded on {other.holder_name} "
                         f"({other.doc_type.name}, #{other.pk}). One payment cannot be used twice.")
    return True


@staff_required
def doc_new(request, type_id=None):
    types = (DocumentType.objects.filter(ministry_id__in=ministry_ids(request.user, "issuer"))
             .select_related("ministry").order_by("ministry__name", "name"))
    if type_id is None:
        return render(request, "portal/type_choose.html", {"types": types})
    dt = get_object_or_404(types, pk=type_id)
    form = DocumentForm(dt, request.POST or None, request.FILES or None,
                        allow_issue_now=request.user.is_superuser)
    if request.method == "POST" and form.is_valid() and not _payment_blocked(form):
        dups = find_duplicates(dt, form.cleaned_data["holder_name"], form.build_data())
        if dups and not request.POST.get("confirm_duplicate"):
            return render(request, "portal/doc_form.html", {"form": form, "doc_type": dt, "editing": False,
                                                            "duplicates": dups})
        doc = Document(ministry=dt.ministry, doc_type=dt, created_by=request.user,
                       holder_name=form.cleaned_data["holder_name"], data=form.build_data())
        if form.cleaned_data.get("photo"):
            doc.photo = form.cleaned_data["photo"]
        doc.save()
        _audit(request, "created", doc)
        if request.user.is_superuser and form.cleaned_data.get("issue_now"):
            doc.approve(request.user, allow_self=True)
            _audit(request, "approved", doc, "super admin, issued immediately")
            messages.success(request, "Issued. The PDF with its QR is ready to download.")
        else:
            messages.success(request, "Draft saved. A different approver must now approve it.")
        return redirect("portal:doc_detail", pk=doc.pk)
    return render(request, "portal/doc_form.html", {"form": form, "doc_type": dt, "editing": False})


@staff_required
def doc_edit(request, pk):
    doc = get_object_or_404(visible_documents(request.user), pk=pk)
    if doc.status != Document.Status.DRAFT:
        raise PermissionDenied("Only drafts can be edited. Revoke and re-issue instead.")
    if not has_role(request.user, doc.ministry_id, "issuer"):
        raise PermissionDenied
    form = DocumentForm(doc.doc_type, request.POST or None, request.FILES or None, instance=doc)
    if request.method == "POST" and form.is_valid() and not _payment_blocked(form, (doc.pk,)):
        dups = find_duplicates(doc.doc_type, form.cleaned_data["holder_name"], form.build_data(),
                               exclude_ids=(doc.pk, doc.replaces_id))
        if dups and not request.POST.get("confirm_duplicate"):
            return render(request, "portal/doc_form.html", {"form": form, "doc_type": doc.doc_type,
                                                            "editing": True, "doc": doc, "duplicates": dups})
        doc.holder_name = form.cleaned_data["holder_name"]
        keep = {k: doc.data[k] for k in KEEP_KEYS if doc.data and k in doc.data}  # not form fields
        doc.data = {**form.build_data(), **keep}
        if form.cleaned_data.get("photo"):
            doc.photo = form.cleaned_data["photo"]
        doc.save()
        _audit(request, "edited", doc)
        messages.success(request, "Draft updated.")
        return redirect("portal:doc_detail", pk=doc.pk)
    return render(request, "portal/doc_form.html", {"form": form, "doc_type": doc.doc_type,
                                                    "editing": True, "doc": doc})


@staff_required
def doc_detail(request, pk):
    doc = get_object_or_404(visible_documents(request.user), pk=pk)
    user = request.user
    is_draft = doc.status == Document.Status.DRAFT
    data = doc.data or {}
    app_state = data.get("online_application", "")
    undecided = app_state in ("received", "rejected")  # staff have not accepted this online application
    accepted_it = str(data.get("accepted_by") or "") == str(user.pk) and not user.is_superuser
    return render(request, "portal/doc_detail.html", {
        "doc": doc,
        "data_items": labelled_items(doc),
        "can_edit": is_draft and has_role(user, doc.ministry_id, "issuer"),
        "can_approve": is_draft and has_role(user, doc.ministry_id, "approver")
                       and (doc.created_by_id != user.id or user.is_superuser)
                       and not undecided and not accepted_it,
        "review_application": is_draft and app_state == "received" and has_role(user, doc.ministry_id, "issuer"),
        "accepted_it": is_draft and app_state == "accepted" and accepted_it,
        "needs_other_approver": is_draft and doc.created_by_id == user.id and not user.is_superuser,
        "can_revoke": doc.status == Document.Status.ACTIVE and has_role(user, doc.ministry_id, "admin"),
        "can_delete": is_draft and (doc.created_by_id == user.id or has_role(user, doc.ministry_id, "admin")),
        "link": verify_url(doc) if doc.status == Document.Status.ACTIVE else "",
        "can_reissue": (doc.status == Document.Status.ACTIVE and has_role(user, doc.ministry_id, "issuer")
                        and not doc.replacements.filter(status=Document.Status.DRAFT).exists()),
        "replacements": doc.replacements.all(),
        "share": _share_links(doc),
        "linked": linked_records(doc, visible_documents(user)),
        "deceased_on": (doc.data or {}).get("deceased_on", ""),
        "paper_serial": (doc.data or {}).get("paper_serial", ""),
        "can_serial": doc.status == Document.Status.ACTIVE and has_role(user, doc.ministry_id, "issuer"),
        "security_code": check_code(doc) if doc.status != Document.Status.DRAFT else "",
        "scan_count": doc.scans.count(),
        "audit": doc.audit.select_related("user")[:15],
        "revoke_form": RevokeForm(),
    })


@staff_required
@require_POST
def doc_approve(request, pk):
    doc = get_object_or_404(visible_documents(request.user), pk=pk)
    if not has_role(request.user, doc.ministry_id, "approver"):
        raise PermissionDenied
    try:
        doc.approve(request.user, allow_self=request.user.is_superuser)
    except ValidationError as e:
        messages.error(request, e.messages[0])
    else:
        _audit(request, "approved", doc)
        messages.success(request, "Approved and issued. The PDF with its QR is ready to download.")
    return redirect("portal:doc_detail", pk=doc.pk)


@staff_required
@require_POST
def doc_revoke(request, pk):
    doc = get_object_or_404(visible_documents(request.user), pk=pk)
    if not has_role(request.user, doc.ministry_id, "admin"):
        raise PermissionDenied
    form = RevokeForm(request.POST)
    if form.is_valid():
        with transaction.atomic():
            doc.revoke(request.user, form.cleaned_data["reason"])
            _audit(request, "revoked", doc, form.cleaned_data["reason"])
        messages.success(request, "Document revoked. Scans now show REVOKED immediately.")
    else:
        messages.error(request, "A reason is required to revoke a document.")
    return redirect("portal:doc_detail", pk=doc.pk)


@staff_required
@require_POST
def doc_delete(request, pk):
    doc = get_object_or_404(visible_documents(request.user), pk=pk)
    if doc.status != Document.Status.DRAFT:
        raise PermissionDenied("Issued documents cannot be deleted; revoke them instead.")
    if not (doc.created_by_id == request.user.id or has_role(request.user, doc.ministry_id, "admin")):
        raise PermissionDenied
    _audit(request, "deleted", None, f"Draft for {doc.holder_name} ({doc.doc_type.name})")
    doc.delete()
    messages.success(request, "Draft deleted.")
    return redirect("portal:doc_list")


@staff_required
def doc_download(request, pk):
    doc = get_object_or_404(visible_documents(request.user), pk=pk)
    if not doc.issued_file:
        raise Http404("No PDF yet. Approve the document first.")
    _audit(request, "downloaded", doc)
    return FileResponse(doc.issued_file.open("rb"), as_attachment=True,
                        filename=doc.issued_file.name.split("/")[-1])


# ---------- bulk tools ----------
MAX_IMPORT_ROWS = 500


def _issuer_types(user):
    return DocumentType.objects.filter(ministry_id__in=ministry_ids(user, "issuer")).select_related("ministry")


@staff_required
def import_template(request, type_id):
    dt = get_object_or_404(_issuer_types(request.user), pk=type_id)
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="import-{dt.pk}.csv"'
    extra = ["issue_date", "expiry_date"] if request.GET.get("legacy") else []
    csv.writer(resp).writerow(["holder_name", *dt.ordered_fields, "external_ref", *extra])
    return resp


@staff_required
def doc_import(request, type_id):
    dt = get_object_or_404(_issuer_types(request.user), pk=type_id)
    keys = list(dt.ordered_fields)
    legacy = request.POST.get("legacy") == "1"
    ctx = {"doc_type": dt, "columns": ["holder_name", *keys, "external_ref"]}
    if request.method != "POST" or "file" not in request.FILES:
        return render(request, "portal/import.html", ctx)

    upload = request.FILES["file"]
    if upload.size > 2 * 1024 * 1024:
        ctx["error"] = "File too large (max 2 MB)."
        return render(request, "portal/import.html", ctx)
    try:
        text = upload.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        ctx["error"] = "Could not read the file. Save it as CSV (UTF-8) and try again."
        return render(request, "portal/import.html", ctx)
    reader = csv.DictReader(io.StringIO(text))
    fields = [(f or "").strip() for f in (reader.fieldnames or [])]
    if "holder_name" not in fields:
        ctx["error"] = "The first row must be a header containing holder_name. Download the template."
        return render(request, "portal/import.html", ctx)
    rows = list(reader)
    if not rows:
        ctx["error"] = "The file has no data rows."
        return render(request, "portal/import.html", ctx)
    if len(rows) > MAX_IMPORT_ROWS:
        ctx["error"] = f"Too many rows (max {MAX_IMPORT_ROWS} per file). Split the file."
        return render(request, "portal/import.html", ctx)

    existing = set(Document.objects.filter(ministry=dt.ministry).exclude(external_ref="")
                   .values_list("external_ref", flat=True))
    seen, errors, good = set(), [], []
    seen_people = set()
    for line, raw in enumerate(rows, start=2):  # line 1 is the header
        row = {k.strip(): (v or "").strip() for k, v in raw.items() if k and isinstance(v, (str, type(None)))}
        data = {"holder_name": row.get("holder_name", "")}
        for key in keys:
            data[f"x_{key}"] = row.get(key, "")
        form = DocumentForm(dt, data)
        problems = []
        if not form.is_valid():
            problems = [f"{name.removeprefix('x_')}: {errs[0]}" for name, errs in form.errors.items()]
        else:  # same person already registered, or listed twice in this file
            built = form.build_data()
            dups = find_duplicates(dt, form.cleaned_data["holder_name"], built)
            if dups:
                problems.append(f"possible duplicate of document #{dups[0].pk}")
            sig = duplicate_signature(dt, form.cleaned_data["holder_name"], built)
            if sig is not None:
                if sig in seen_people:
                    problems.append("same person appears twice in this file")
                seen_people.add(sig)
        ref = row.get("external_ref", "")[:100]
        issued = expires = None
        if legacy:
            issued = parse_date(row.get("issue_date", ""))
            if issued is None:
                problems.append("issue_date: use YYYY-MM-DD")
            if row.get("expiry_date"):
                expires = parse_date(row.get("expiry_date", ""))
                if expires is None or (issued and expires < issued):
                    problems.append("expiry_date: invalid")
        if ref:
            if ref in existing or ref in seen:
                problems.append("external_ref already used")
            seen.add(ref)
        if problems:
            errors.append((line, "; ".join(problems)))
        else:
            good.append((form, ref, issued, expires))

    if errors:
        ctx.update(errors=errors[:100], error_count=len(errors), row_count=len(rows))
        return render(request, "portal/import.html", ctx)
    if request.POST.get("action") != "import":
        ctx["checked"] = len(good)
        return render(request, "portal/import.html", ctx)

    with transaction.atomic():
        for form, ref, issued, expires in good:
            doc = Document.objects.create(
                ministry=dt.ministry, doc_type=dt, created_by=request.user,
                holder_name=form.cleaned_data["holder_name"], data=form.build_data(), external_ref=ref,
                is_legacy=legacy, issued_at=_midnight(issued) if legacy else None,
                expires_at=_midnight(expires) if (legacy and expires) else None)
            _audit(request, "created", doc, "bulk CSV import" + (" (registered paper)" if legacy else ""))
    messages.success(request, f"{len(good)} drafts created. An approver can now approve them in one go.")
    return redirect(f"{reverse('portal:doc_list')}?status=draft")


@staff_required
@require_POST
def doc_bulk(request):
    ids = [i for i in request.POST.getlist("ids") if i.isdigit()]
    docs = list(visible_documents(request.user).filter(pk__in=ids))
    action = request.POST.get("action")
    if not docs:
        messages.warning(request, "Select at least one document first.")
        return redirect(request.META.get("HTTP_REFERER") or "portal:doc_list")

    if action == "approve":
        ok = skipped = 0
        for d in docs:
            if d.status != Document.Status.DRAFT or not has_role(request.user, d.ministry_id, "approver"):
                skipped += 1
                continue
            try:
                d.approve(request.user, allow_self=request.user.is_superuser)
            except ValidationError:
                skipped += 1  # includes drafts you created yourself
                continue
            _audit(request, "approved", d, "bulk approve")
            ok += 1
        if ok:
            messages.success(request, f"{ok} approved and issued.")
        if skipped:
            messages.warning(request, f"{skipped} skipped (not a draft, no approver role, or created by you).")
        return redirect(request.META.get("HTTP_REFERER") or "portal:doc_list")

    if action == "download":
        files = [d for d in docs if d.issued_file]
        if not files:
            messages.warning(request, "None of the selected documents have a PDF yet.")
            return redirect(request.META.get("HTTP_REFERER") or "portal:doc_list")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for d in files:
                with d.issued_file.open("rb") as f:
                    z.writestr(d.issued_file.name.split("/")[-1], f.read())
                _audit(request, "downloaded", d, "bulk zip")
        resp = HttpResponse(buf.getvalue(), content_type="application/zip")
        resp["Content-Disposition"] = 'attachment; filename="documents.zip"'
        return resp

    if action == "sheet":
        cards = [d for d in docs if d.doc_type.layout == "card" and d.effective_status == "VALID"]
        if not cards:
            messages.warning(request, "Select valid ID cards. Letters and inactive documents cannot go on a card sheet.")
            return redirect(request.META.get("HTTP_REFERER") or "portal:doc_list")
        pdf = build_sheet_pdf(cards)
        for d in cards:
            _audit(request, "printed", d, "card sheet")
        resp = HttpResponse(pdf, content_type="application/pdf")
        resp["Content-Disposition"] = 'attachment; filename="card-sheet.pdf"'
        return resp

    if action == "renew":
        ok = skipped = 0
        for d in docs:
            if (d.status != Document.Status.ACTIVE or not has_role(request.user, d.ministry_id, "issuer")
                    or d.replacements.filter(status=Document.Status.DRAFT).exists()):
                skipped += 1
                continue
            new = Document.objects.create(
                ministry=d.ministry, doc_type=d.doc_type, holder_name=d.holder_name, data=_replacement_data(d),
                photo=d.photo.name if d.photo else "", created_by=request.user, replaces=d)
            _audit(request, "reissue_started", new, f"renewal of document {d.pk} (bulk)")
            ok += 1
        if ok:
            messages.success(request, f"{ok} renewal drafts created. An approver can approve them in one go; "
                                      "each old document stays valid until its renewal is approved.")
        if skipped:
            messages.warning(request, f"{skipped} skipped (not issued, no issuer role, or a renewal is already waiting).")
        return redirect(request.META.get("HTTP_REFERER") or "portal:doc_list")

    if action in ("print_a4", "print_a5"):
        certs = [d for d in docs if d.effective_status == "VALID" and d.doc_type.layout == "letter"
                 and (d.doc_type.layout_config or {}).get("style") == "certificate" and not d.is_legacy]
        if not certs:
            messages.warning(request, "Select valid certificates (certificate style) to print.")
            return redirect(request.META.get("HTTP_REFERER") or "portal:doc_list")
        size = "a5" if action == "print_a5" else "a4"
        pdf = build_print_pdf(certs, size)
        for d in certs:
            _audit(request, "printed", d, f"certificate print {size.upper()}")
        resp = HttpResponse(pdf, content_type="application/pdf")
        resp["Content-Disposition"] = f'attachment; filename="certificates-{size}.pdf"'
        return resp

    if action == "labels":
        stickers = [d for d in docs if d.effective_status == "VALID"]
        if not stickers:
            messages.warning(request, "Select valid (approved) documents to print QR stickers.")
            return redirect(request.META.get("HTTP_REFERER") or "portal:doc_list")
        pdf = build_label_sheet_pdf(stickers)
        for d in stickers:
            _audit(request, "printed", d, "sticker sheet")
        resp = HttpResponse(pdf, content_type="application/pdf")
        resp["Content-Disposition"] = 'attachment; filename="qr-stickers.pdf"'
        return resp

    messages.error(request, "Unknown action.")
    return redirect("portal:doc_list")


# ---------- analytics and public reports ----------
def _scan_results(scans):
    return [{"label": status_label(r["result"]), "n": r["n"]}
            for r in scans.values("result").annotate(n=Count("id")).order_by("-n")]


@staff_required
def analytics(request):
    user = request.user
    docs = visible_documents(user)
    now = timezone.now()
    since = now - timedelta(days=30)
    scans = ScanLog.objects.filter(document__in=docs, scanned_at__gte=since)

    counts = {r["day"]: r["n"] for r in
              scans.annotate(day=TruncDate("scanned_at")).values("day").annotate(n=Count("id"))}
    today = timezone.localdate()
    days = [today - timedelta(days=i) for i in range(29, -1, -1)]
    per_day = [(d, counts.get(d, 0)) for d in days]
    peak = max([n for _, n in per_day] + [1])

    suspicious = (ScanLog.objects.filter(document__in=docs, scanned_at__gte=now - timedelta(days=1))
                  .values("document_id", "document__holder_name", "document__doc_type__name")
                  .annotate(ips=Count("ip", distinct=True), n=Count("id"))
                  .filter(ips__gte=10).order_by("-ips")[:10])
    return render(request, "portal/analytics.html", {
        "total": scans.count(),
        "per_day": [(d, n, round(n * 100 / peak)) for d, n in per_day],
        "by_result": _scan_results(scans),
        "by_ministry": scans.values("document__ministry__name").annotate(n=Count("id")).order_by("-n"),
        "top": (scans.values("document_id", "document__holder_name", "document__doc_type__name")
                .annotate(n=Count("id")).order_by("-n")[:10]),
        "suspicious": suspicious,
        "forged": (ScanLog.objects.filter(document__isnull=True, scanned_at__gte=since).count()
                   if user.is_superuser else None),
    })


@staff_required
def reports(request):
    qs = (Report.objects.filter(document__in=visible_documents(request.user))
          .select_related("document", "document__ministry", "document__doc_type", "handled_by"))
    if request.GET.get("show") != "all":
        qs = qs.filter(status=Report.Status.OPEN)
    return render(request, "portal/reports.html", {
        "reports": qs[:100], "show_all": request.GET.get("show") == "all",
        "admin_ids": set(ministry_ids(request.user, "admin")),
    })


@staff_required
@require_POST
def report_close(request, pk):
    rep = get_object_or_404(Report.objects.filter(document__in=visible_documents(request.user)), pk=pk)
    if not has_role(request.user, rep.document.ministry_id, "admin"):
        raise PermissionDenied
    rep.status = Report.Status.CLOSED
    rep.handled_by = request.user
    rep.handled_at = timezone.now()
    rep.save(update_fields=["status", "handled_by", "handled_at"])
    _audit(request, "report_closed", rep.document, rep.reason[:100])
    messages.success(request, "Report marked as reviewed.")
    return redirect("portal:reports")


def _share_links(doc):
    """Prefilled WhatsApp / SMS message with the verification link, for telling the family it is ready."""
    if doc.status != Document.Status.ACTIVE:
        return {}
    text = quote(f"{doc.doc_type.name}: {doc.holder_name}. Waa diyaar / Ready. Hubi / Verify: {verify_url(doc)}")
    raw = str((doc.data or {}).get("contact_phone", "")).strip()
    phone = re.sub(r"\D", "", raw)  # entered with the country code, e.g. +252 ...
    if raw.startswith("00"):
        phone = phone[2:]
    return {"whatsapp": f"https://wa.me/{phone}?text={text}",
            "sms": f"sms:{'+' + phone if phone else ''}?body={text}", "has_phone": bool(phone)}


def _money(value):
    try:
        return float(str(value).replace(",", "").replace("$", "").strip())
    except ValueError:
        return 0.0


@staff_required
def registry(request):
    """Municipal statistics: what was issued, by whom, fees, and how often certificates are checked."""
    docs = visible_documents(request.user)
    this_year = timezone.localdate().year
    try:
        year = int(request.GET.get("year") or this_year)
    except ValueError:
        year = this_year
    issued = docs.filter(issued_at__year=year).exclude(status=Document.Status.DRAFT)

    months = list(range(1, 13))
    grid = {}
    for r in (issued.annotate(m=TruncMonth("issued_at")).values("doc_type__name", "m").annotate(n=Count("id"))):
        grid.setdefault(r["doc_type__name"], {})[r["m"].month] = r["n"]
    table = [(name, [cells.get(m, 0) for m in months], sum(cells.values())) for name, cells in sorted(grid.items())]
    month_totals = [sum(row[1][i] for row in table) for i in range(12)]

    if request.GET.get("csv"):
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="registry-{year}.csv"'
        w = csv.writer(resp)
        w.writerow(["document type", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "total"])
        for name, cells, total in table:
            w.writerow([name, *cells, total])
        w.writerow(["All", *month_totals, sum(month_totals)])
        return resp

    sex, places, fees, by_method = Counter(), Counter(), {}, Counter()
    for name, data in issued.values_list("doc_type__name", "data")[:20000]:
        data = data or {}
        if data.get("sex"):
            sex[str(data["sex"]).strip().title()] += 1
        if data.get("place_of_birth"):
            places[str(data["place_of_birth"]).strip().title()] += 1
        if data.get("fee_paid"):
            fees[name] = fees.get(name, 0.0) + _money(data["fee_paid"])
            by_method[method_name(data.get("payment_method")) or "Not recorded"] += _money(data["fee_paid"])
    scans = ScanLog.objects.filter(document__in=issued)
    return render(request, "portal/registry.html", {
        "year": year, "years": range(this_year, this_year - 5, -1), "months": ("J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"),
        "table": table, "month_totals": month_totals, "grand": sum(month_totals),
        "by_issuer": issued.values("created_by__username").annotate(n=Count("id")).order_by("-n")[:15],
        "by_approver": issued.exclude(approved_by=None).values("approved_by__username").annotate(n=Count("id")).order_by("-n")[:15],
        "sex": sex.most_common(), "places": places.most_common(10),
        "fees": sorted(fees.items()), "by_method": sorted(by_method.items()), "fee_total": round(sum(fees.values()), 2),
        "scan_total": scans.count(), "scan_by_result": _scan_results(scans),
        "open_reports": Report.objects.filter(document__in=issued, status=Report.Status.OPEN).count(),
        "revoked": issued.filter(status=Document.Status.REVOKED).count(),
        "duplicates": issued.filter(data__has_key="copy_no").count(),
    })


# ---------- reissue / renewal ----------
KEEP_KEYS = ("printed_at", "printed_by", "copy_no", "tracking_no", "online_application", "application_note", "accepted_by",
             "deceased_on", "death_doc", "paper_serial")
NOT_COPIED = ("tracking_no", "online_application", "application_note", "accepted_by", "paper_serial",
              "payment_method", "payment_ref", "fee_paid", "receipt_no", "printed_at", "printed_by")


def _replacement_data(old, duplicate=False):
    """Data for a replacement draft: same record; a duplicate copy is marked, a renewal is a fresh original."""
    data = {k: v for k, v in (old.data or {}).items() if k not in NOT_COPIED}
    if duplicate:  # lost certificate: same record and number, marked "Duplicate copy No. N"
        try:
            data["copy_no"] = str(int(data.get("copy_no") or 1) + 1)
        except (TypeError, ValueError):
            data["copy_no"] = "2"
    else:
        data.pop("copy_no", None)
    return data

@staff_required
@require_POST
def doc_reissue(request, pk):
    old = get_object_or_404(visible_documents(request.user), pk=pk)
    if not has_role(request.user, old.ministry_id, "issuer"):
        raise PermissionDenied
    if old.status != Document.Status.ACTIVE:
        messages.error(request, "Only issued documents can be reissued.")
        return redirect("portal:doc_detail", pk=old.pk)
    pending = old.replacements.filter(status=Document.Status.DRAFT).first()
    if pending:
        messages.warning(request, "A replacement is already waiting for approval.")
        return redirect("portal:doc_detail", pk=pending.pk)
    duplicate = request.POST.get("kind") == "duplicate"
    data = _replacement_data(old, duplicate)
    new = Document.objects.create(
        ministry=old.ministry, doc_type=old.doc_type, holder_name=old.holder_name, data=data,
        photo=old.photo.name if old.photo else "", created_by=request.user, replaces=old)
    _audit(request, "reissue_started", new, f"replaces document {old.pk}" + (" (duplicate copy)" if duplicate else ""))
    messages.success(request, "Replacement draft created. Update any details, then have it approved. "
                              "The old document stops being valid only when the new one is approved.")
    return redirect("portal:doc_edit", pk=new.pk)


# ---------- two-factor login ----------
def _safe_next(request):
    nxt = request.POST.get("next") or request.GET.get("next") or ""
    ok = nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()},
                                                 require_https=request.is_secure())
    return nxt if ok else reverse("portal:dashboard")


@login_required
@ratelimit(key="ip", rate="20/m", method="POST", block=True)
def twofa_verify(request):
    device = TotpDevice.objects.filter(user=request.user, confirmed=True).first()
    if device is None:
        return redirect("portal:twofa_setup")
    error = ""
    if request.method == "POST":
        counter = totp.check(device.secret, request.POST.get("code", ""), device.last_counter)
        if counter:
            device.last_counter = counter
            device.save(update_fields=["last_counter"])
            request.session["otp_user_id"] = request.user.pk
            _audit(request, "2fa_ok")
            return redirect(_safe_next(request))
        left = totp.consume_backup(device.backup_hashes, request.POST.get("code", ""))
        if left is not None:  # a one-time recovery code
            device.backup_hashes = left
            device.save(update_fields=["backup_hashes"])
            request.session["otp_user_id"] = request.user.pk
            _audit(request, "2fa_backup_used", None, f"{len(left)} recovery codes left")
            messages.warning(request, f"You used a recovery code. {len(left)} left. Generate new codes soon.")
            return redirect(_safe_next(request))
        _audit(request, "2fa_failed")
        error = "That code is wrong or was already used. Wait for the next code and try again."
    return render(request, "portal/twofa_verify.html", {"error": error, "next": request.GET.get("next", "")})


@login_required
@ratelimit(key="ip", rate="20/m", method="POST", block=True)
def twofa_setup(request):
    user = request.user
    device = TotpDevice.objects.filter(user=user).first()
    if device and device.confirmed:
        if request.session.get("otp_user_id") != user.pk:
            return redirect("portal:twofa_verify")
        return render(request, "portal/twofa_setup.html", {
            "enabled": True, "required": required_for(user), "codes_left": len(device.backup_hashes or [])})
    if device is None:
        device = TotpDevice.objects.create(user=user, secret=totp.new_secret())
    error = ""
    if request.method == "POST":
        counter = totp.check(device.secret, request.POST.get("code", ""), 0)
        if counter:
            plain, hashes = totp.new_backup_codes()
            device.confirmed = True
            device.last_counter = counter
            device.backup_hashes = hashes
            device.save(update_fields=["confirmed", "last_counter", "backup_hashes"])
            request.session["otp_user_id"] = user.pk
            _audit(request, "2fa_enabled")
            return render(request, "portal/twofa_codes.html", {"codes": plain, "first": True})
        error = "That code is not correct. Check the phone clock is automatic, then try the newest code."
    uri = totp.otpauth_uri(device.secret, user.get_username(), "Document Verification")
    return render(request, "portal/twofa_setup.html", {
        "enabled": False, "svg": totp.qr_svg(uri), "secret": device.secret,
        "secret_spaced": " ".join(device.secret[i:i + 4] for i in range(0, len(device.secret), 4)), "error": error,
        "required": required_for(user)})


@login_required
@require_POST
def twofa_disable(request):
    device = TotpDevice.objects.filter(user=request.user, confirmed=True).first()
    if required_for(request.user):
        messages.error(request, "Two-factor login is required for your account and cannot be turned off.")
    elif device and request.session.get("otp_user_id") == request.user.pk \
            and totp.check(device.secret, request.POST.get("code", ""), device.last_counter):
        device.delete()
        _audit(request, "2fa_disabled")
        messages.success(request, "Two-factor login turned off.")
    else:
        messages.error(request, "Wrong code. Two-factor login was not changed.")
    return redirect("portal:twofa_setup")


# ---------- exports ----------
def _cell(value):
    s = "" if value is None else str(value)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s  # blocks spreadsheet formula injection


def _export_scope(request):
    allowed = ministry_ids(request.user, "admin")
    if not allowed:
        raise PermissionDenied("Exports are for ministry admins.")
    mid = request.GET.get("ministry", "")
    ids = [int(mid)] if mid.isdigit() and int(mid) in allowed else allowed
    return ids, parse_date(request.GET.get("from", "") or ""), parse_date(request.GET.get("to", "") or "")


@staff_required
def exports(request):
    allowed = ministry_ids(request.user, "admin")
    if not allowed:
        raise PermissionDenied("Exports are for ministry admins.")
    return render(request, "portal/exports.html", {"ministries": Ministry.objects.filter(pk__in=allowed)})


@staff_required
def export_download(request):
    ids, d_from, d_to = _export_scope(request)
    kind = request.GET.get("kind", "documents")
    stamp = timezone.localdate().isoformat()
    LIMIT = 50000

    if kind == "summary":
        return _summary_pdf(request, ids, d_from, d_to)

    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="{kind}-{stamp}.csv"'
    resp.write("\ufeff")  # lets Excel open UTF-8 (Somali characters) correctly
    w = csv.writer(resp)
    if kind == "documents":
        qs = Document.objects.filter(ministry_id__in=ids).select_related("ministry", "doc_type", "created_by", "approved_by")
        if d_from:
            qs = qs.filter(created_at__date__gte=d_from)
        if d_to:
            qs = qs.filter(created_at__date__lte=d_to)
        w.writerow(["ministry", "document_type", "holder", "status", "issued", "expires", "short_code",
                    "external_ref", "created_by", "approved_by", "created_at"])
        for d in qs.order_by("-created_at")[:LIMIT]:
            w.writerow([_cell(x) for x in (
                d.ministry.name, d.doc_type.name, d.holder_name, d.effective_status,
                d.issued_at.date() if d.issued_at else "", d.expires_at.date() if d.expires_at else "",
                d.short_code, d.external_ref, d.created_by.get_username(),
                d.approved_by.get_username() if d.approved_by else "", d.created_at.strftime("%Y-%m-%d %H:%M"))])
    elif kind == "scans":
        qs = ScanLog.objects.filter(document__ministry_id__in=ids).select_related("document", "document__ministry")
        if d_from:
            qs = qs.filter(scanned_at__date__gte=d_from)
        if d_to:
            qs = qs.filter(scanned_at__date__lte=d_to)
        w.writerow(["time", "ministry", "document_holder", "result", "ip"])
        for s in qs.order_by("-scanned_at")[:LIMIT]:
            w.writerow([_cell(x) for x in (s.scanned_at.strftime("%Y-%m-%d %H:%M:%S"), s.document.ministry.name,
                                           s.document.holder_name, s.result, s.ip)])
    elif kind == "audit":
        qs = AuditLog.objects.filter(document__ministry_id__in=ids).select_related("user", "document")
        if d_from:
            qs = qs.filter(at__date__gte=d_from)
        if d_to:
            qs = qs.filter(at__date__lte=d_to)
        w.writerow(["time", "user", "action", "document_holder", "detail", "ip"])
        for a in qs.order_by("-at")[:LIMIT]:
            w.writerow([_cell(x) for x in (a.at.strftime("%Y-%m-%d %H:%M:%S"), a.user.get_username() if a.user else "",
                                           a.action, a.document.holder_name if a.document else "", a.detail, a.ip)])
    else:
        raise Http404
    return resp


def _summary_pdf(request, ids, d_from, d_to):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    docs = Document.objects.filter(ministry_id__in=ids).select_related("ministry", "doc_type")
    scans = ScanLog.objects.filter(document__ministry_id__in=ids)
    if d_from:
        docs, scans = docs.filter(created_at__date__gte=d_from), scans.filter(scanned_at__date__gte=d_from)
    if d_to:
        docs, scans = docs.filter(created_at__date__lte=d_to), scans.filter(scanned_at__date__lte=d_to)

    by_type = Counter((d.ministry.name, d.doc_type.name, d.effective_status) for d in docs[:50000])
    rows = [["Ministry", "Document type", "Status", "Count"]] + [[a, b, c, n] for (a, b, c), n in sorted(by_type.items())]
    scan_rows = [["Scan result", "Count"]] + [[r["result"], r["n"]] for r in
                                              scans.values("result").annotate(n=Count("id")).order_by("-n")]
    names = ", ".join(Ministry.objects.filter(pk__in=ids).values_list("name", flat=True))
    period = f"{d_from or 'start'} to {d_to or 'today'}"

    def table(data):
        t = Table(data, repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0b5d3b")),
                               ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                               ("FONTSIZE", (0, 0), (-1, -1), 8),
                               ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#bbbbbb")),
                               ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f3f5f4")])]))
        return t

    styles = getSampleStyleSheet()
    out = io.BytesIO()
    SimpleDocTemplate(out, pagesize=A4, title="Verification summary").build([
        Paragraph("Document verification summary", styles["Title"]),
        Paragraph(f"{names}<br/>Period: {period}<br/>Generated: {timezone.localtime():%d %b %Y %H:%M}", styles["Normal"]),
        Spacer(1, 12), Paragraph("Documents", styles["Heading2"]), table(rows),
        Spacer(1, 12), Paragraph(f"Public scans ({scans.count()})", styles["Heading2"]), table(scan_rows)])
    resp = HttpResponse(out.getvalue(), content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="summary-{timezone.localdate()}.pdf"'
    return resp


# ---------- template design ----------
def _admin_types(user):
    return DocumentType.objects.filter(ministry_id__in=ministry_ids(user, "admin")).select_related("ministry")


def _save_background(upload):
    """Re-encode as JPEG (drops metadata) and keep it private, outside the public media paths."""
    upload.seek(0)
    img = Image.open(upload).convert("RGBA")
    flat = Image.new("RGB", img.size, "white")
    flat.paste(img, mask=img.split()[-1])
    flat.thumbnail((2480, 3508))
    out = io.BytesIO()
    flat.save(out, "JPEG", quality=90)
    return default_storage.save(f"backgrounds/{uuid.uuid4().hex}.jpg", ContentFile(out.getvalue()))


@staff_required
def design_list(request):
    types = _admin_types(request.user).order_by("ministry__name", "name")
    if not types:
        raise PermissionDenied("Design is for ministry admins.")
    return render(request, "portal/design_list.html", {"types": types})


@staff_required
def design_edit(request, type_id):
    dt = get_object_or_404(_admin_types(request.user), pk=type_id)
    form = DesignForm(dt, request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        config = form.config()
        # keep settings the form does not edit (e.g. style="certificate", header lines, rows)
        for key, value in (dt.layout_config or {}).items():
            if key not in form.fields and key not in ("background", "remove_background"):
                config.setdefault(key, value)
        upload = form.cleaned_data.get("background")
        if upload:
            config["background"] = _save_background(upload)
        elif not form.cleaned_data.get("remove_background") and (dt.layout_config or {}).get("background"):
            config["background"] = dt.layout_config["background"]
        dt.layout_config = config
        dt.save(update_fields=["layout_config"])
        _audit(request, "design_updated", None, f"{dt.ministry.name}: {dt.name}")
        messages.success(request, "Design saved. It applies to documents issued from now on; "
                                  "already issued PDFs do not change.")
        if request.POST.get("action") == "preview":
            return redirect("portal:design_edit", type_id=dt.pk)  # shows the new preview beside the form
        return redirect("portal:design_list")
    return render(request, "portal/design_form.html", {"form": form, "doc_type": dt})


@xframe_options_sameorigin
@staff_required
def design_preview(request, type_id):
    dt = get_object_or_404(_admin_types(request.user), pk=type_id)
    now = timezone.now()
    data = {}
    for key, spec in (dt.fields_schema or {}).items():
        kind = spec.get("type", "text") if isinstance(spec, dict) else spec
        data[key] = {"date": "1990-01-01", "number": "123"}.get(kind, "Sample")
    pid = uuid.uuid4()
    doc = Document(ministry=dt.ministry, doc_type=dt, holder_name="Sample Holder Name", data=data, public_id=pid,
                   issued_at=now, expires_at=now + timedelta(days=dt.validity_days or 365),
                   status=Document.Status.ACTIVE, short_code=short_code_for(pid))
    doc._preview_photo = placeholder_photo_bytes()
    resp = HttpResponse(build_pdf(doc, preview=True), content_type="application/pdf")
    resp["Content-Disposition"] = 'inline; filename="design-preview.pdf"'
    return resp


@login_required
@require_POST
def twofa_codes(request):
    """New set of one-time recovery codes (the old ones stop working)."""
    device = TotpDevice.objects.filter(user=request.user, confirmed=True).first()
    if device is None or request.session.get("otp_user_id") != request.user.pk:
        return redirect("portal:twofa_verify")
    plain, hashes = totp.new_backup_codes()
    device.backup_hashes = hashes
    device.save(update_fields=["backup_hashes"])
    _audit(request, "2fa_codes_regenerated")
    return render(request, "portal/twofa_codes.html", {"codes": plain, "first": False})


# ---------- register existing paper documents ----------
def _midnight(d):
    return timezone.make_aware(dt_mod.datetime.combine(d, dt_mod.time(12, 0)))


@staff_required
def legacy_new(request, type_id=None):
    types = _issuer_types(request.user).order_by("ministry__name", "name")
    if type_id is None:
        return render(request, "portal/legacy_choose.html", {"types": types})
    dt = get_object_or_404(types, pk=type_id)
    form = LegacyForm(dt, request.POST or None, request.FILES or None, allow_issue_now=request.user.is_superuser)
    if request.method == "POST" and form.is_valid():
        c = form.cleaned_data
        ref = c.get("reference", "")
        if ref and Document.objects.filter(ministry=dt.ministry, external_ref=ref).exists():
            form.add_error("reference", "A paper with this number is already registered.")
        else:
            doc = Document(ministry=dt.ministry, doc_type=dt, created_by=request.user, is_legacy=True,
                           holder_name=c["holder_name"], data=form.build_data(), external_ref=ref,
                           issued_at=_midnight(c["issue_date"]),
                           expires_at=_midnight(c["expiry_date"]) if c.get("expiry_date") else None)
            if c.get("photo"):
                doc.photo = c["photo"]
            if c.get("scan"):
                doc.legacy_scan = c["scan"]
            doc.save()
            _audit(request, "legacy_registered", doc)
            if request.user.is_superuser and c.get("issue_now"):
                doc.approve(request.user, allow_self=True)
                _audit(request, "approved", doc, "super admin, issued immediately")
                messages.success(request, "Registered. Download the QR sticker and stick it on the paper.")
            else:
                messages.success(request, "Saved as a draft. A different approver must approve it before the sticker is valid.")
            return redirect("portal:doc_detail", pk=doc.pk)
    return render(request, "portal/legacy_form.html", {"form": form, "doc_type": dt})


@staff_required
def doc_scan(request, pk):
    doc = get_object_or_404(visible_documents(request.user), pk=pk)
    if not doc.legacy_scan:
        raise Http404
    _audit(request, "downloaded", doc, "legacy scan")
    return FileResponse(doc.legacy_scan.open("rb"), as_attachment=True, filename=doc.legacy_scan.name.split("/")[-1])


# ---------- health and backups (super admin) ----------
STARTED = timezone.now()


def _gz_response(data):
    resp = HttpResponse(data, content_type="application/gzip")
    resp["Content-Disposition"] = f'attachment; filename="backup-{timezone.localdate()}.json.gz"'
    return resp


@login_required
def health(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    from django.contrib.auth import get_user_model
    from api.models import WebhookDelivery

    t0 = time.perf_counter()
    with connection.cursor() as cur:
        cur.execute("SELECT 1")
    db_ms = round((time.perf_counter() - t0) * 1000, 1)

    now = timezone.now()
    day = now - timedelta(days=1)
    stored = StoredFile.objects.aggregate(n=Count("id"), size=Sum("size"))
    last_backup = AuditLog.objects.filter(action__in=["backup_downloaded", "backup_cron"]).order_by("-at").first()
    no_2fa = get_user_model().objects.filter(is_superuser=True, is_active=True).exclude(totp__confirmed=True).count()
    try:
        import pyhanko  # noqa: F401
        signing = "trusted certificate" if os.environ.get("PDF_SIGN_P12_BASE64") else "self-signed certificate"
        if os.environ.get("PDF_SIGNING", "1") != "1":
            signing = "turned off"
    except ImportError:
        signing = "unavailable (pyHanko not installed)"

    checks = [
        ("Debug mode is off", not settings.DEBUG, "DEBUG must be 0 in production"),
        ("HTTPS is enforced", bool(getattr(settings, "SECURE_SSL_REDIRECT", False)), ""),
        ("Signing key is strong", len(settings.VERIFY_SIGNING_KEY) >= 32, "Use 40+ random characters"),
        ("Two-factor login policy", settings.REQUIRE_2FA != "off", f"REQUIRE_2FA={settings.REQUIRE_2FA}"),
        ("Super admins all use 2FA", no_2fa == 0, f"{no_2fa} super admin(s) have not enrolled" if no_2fa else ""),
        ("Scheduled backup token set", bool(os.environ.get("BACKUP_TOKEN")), "Set BACKUP_TOKEN and use the GitHub workflow"),
        ("Backup in the last 2 days", bool(last_backup and last_backup.at > now - timedelta(days=2)),
         f"Last: {last_backup.at:%d %b %H:%M}" if last_backup else "No backup recorded"),
    ]
    stats = [
        ("Database response", f"{db_ms} ms"),
        ("App running since", f"{timezone.localtime(STARTED):%d %b %H:%M} (restarts on free hosting wipe nothing, but cause slow first requests)"),
        ("Documents", Document.objects.count()),
        ("Public scans, 24 h", ScanLog.objects.filter(scanned_at__gte=day).count()),
        ("Forged / unknown codes, 24 h", ScanLog.objects.filter(document__isnull=True, scanned_at__gte=day).count()),
        ("Open public reports", Report.objects.filter(status=Report.Status.OPEN).count()),
        ("Failed 2FA attempts, 24 h", AuditLog.objects.filter(action="2fa_failed", at__gte=day).count()),
        ("Failed webhook deliveries, 24 h", WebhookDelivery.objects.filter(status="failed", created_at__gte=day).count()),
        ("Files stored in database", f"{stored['n'] or 0} files, {round((stored['size'] or 0) / 1048576, 1)} MB"),
        ("File storage", os.environ.get("FILE_STORAGE", "filesystem")),
        ("PDF digital signing", signing),
    ]
    return render(request, "portal/health.html", {"checks": checks, "stats": stats})


@login_required
@require_POST
def backup_download(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    _audit(request, "backup_downloaded")
    return _gz_response(make_backup())


@csrf_exempt
@ratelimit(key="ip", rate="10/h", block=True)
def backup_cron(request):
    """For a scheduler (see .github/workflows/backup.yml): Authorization: Bearer <BACKUP_TOKEN>."""
    expected = os.environ.get("BACKUP_TOKEN", "")
    header = request.META.get("HTTP_AUTHORIZATION", "")
    if not expected or not header.startswith("Bearer ") or not hmac.compare_digest(header[7:].strip(), expected):
        raise Http404
    AuditLog.objects.create(user=None, action="backup_cron", detail="scheduled download",
                            ip=request.META.get("REMOTE_ADDR"))
    return _gz_response(make_backup())


# ---------- online applications from the public ----------
@staff_required
def applications(request):
    docs = (visible_documents(request.user)
            .filter(doc_type__in=_issuer_types(request.user), status=Document.Status.DRAFT,
                    data__online_application="received").order_by("created_at"))
    rows = [(d, labelled_items(d, skip=("tracking_no",)),
             find_duplicates(d.doc_type, d.holder_name, d.data or {}, exclude_ids=(d.pk,)))
            for d in docs[:100]]
    return render(request, "portal/applications.html", {"rows": rows})


@staff_required
@require_POST
def application_decide(request, pk):
    doc = get_object_or_404(visible_documents(request.user), pk=pk)
    if not has_role(request.user, doc.ministry_id, "issuer"):
        raise PermissionDenied
    if doc.status != Document.Status.DRAFT or (doc.data or {}).get("online_application") != "received":
        messages.warning(request, "This application was already handled.")
        return redirect("portal:applications")
    decision, note = request.POST.get("decision"), request.POST.get("note", "").strip()[:200]
    data = dict(doc.data or {})
    if decision == "accept":
        data["online_application"] = "accepted"
        data["accepted_by"] = request.user.pk
        doc.data = data
        doc.save(update_fields=["data"])
        _audit(request, "app_accepted", doc, data.get("tracking_no", ""))
        messages.success(request, "Accepted. Check the details, then a different approver approves and issues it.")
        return redirect("portal:doc_detail", pk=doc.pk)
    if decision == "reject":
        if not note:
            messages.error(request, "Write a short reason; the applicant sees it when they track the application.")
            return redirect("portal:applications")
        data["online_application"] = "rejected"
        data["application_note"] = note
        doc.data = data
        doc.save(update_fields=["data"])
        _audit(request, "app_rejected", doc, note)
        messages.success(request, "Application rejected. The applicant will see your reason.")
    return redirect("portal:applications")


# ---------- renewals ----------
def _renewal_share(doc):
    raw = str((doc.data or {}).get("contact_phone", "")).strip()
    phone = re.sub(r"\D", "", raw)
    if raw.startswith("00"):
        phone = phone[2:]
    text = quote(f"{doc.doc_type.name}: {doc.holder_name}. Wuxuu dhacayaa / Expires "
                 f"{doc.expires_at:%d/%m/%Y}. Fadlan cusbooneysii / Please renew.")
    return {"whatsapp": f"https://wa.me/{phone}?text={text}", "sms": f"sms:{'+' + phone if phone else ''}?body={text}"}


@staff_required
def expiring(request):
    try:
        days = max(1, min(int(request.GET.get("days") or 30), 365))
    except ValueError:
        days = 30
    now = timezone.now()
    docs = (visible_documents(request.user)
            .filter(status=Document.Status.ACTIVE, expires_at__gte=now - timedelta(days=30),
                    expires_at__lte=now + timedelta(days=days))
            .exclude(replacements__status=Document.Status.DRAFT).order_by("expires_at"))
    rows = [(d, d.expires_at < now, _renewal_share(d)) for d in docs[:300]]
    return render(request, "portal/expiring.html", {"rows": rows, "days": days})


# ---------- security ----------
def _is_admin_somewhere(user):
    return user.is_superuser or bool(ministry_ids(user, "admin"))


@staff_required
def security(request):
    if not _is_admin_somewhere(request.user):
        raise PermissionDenied
    now = timezone.now()
    ctx = {"is_super": request.user.is_superuser}
    if request.user.is_superuser:
        ctx["new_devices"] = (AuditLog.objects.filter(action="login_new_device", at__gte=now - timedelta(days=30))
                              .select_related("user")[:50])
        ctx["failed"] = (AuditLog.objects.filter(action="login_failed", at__gte=now - timedelta(days=7))
                         .values("ip").annotate(n=Count("id")).order_by("-n")[:15])
    admin_ids = ministry_ids(request.user, "admin")
    ctx["serials"] = (visible_documents(request.user).filter(ministry_id__in=admin_ids)
                      .filter(data__has_key="paper_serial")
                      .order_by("-issued_at")[:50])
    return render(request, "portal/security.html", ctx)


@staff_required
def audit_export(request):
    if not _is_admin_somewhere(request.user):
        raise PermissionDenied
    start = parse_date(request.GET.get("from", "")) or (timezone.localdate() - timedelta(days=30))
    end = parse_date(request.GET.get("to", "")) or timezone.localdate()
    def day_start(d):
        return timezone.make_aware(dt_mod.datetime.combine(d, dt_mod.time.min))
    qs = AuditLog.objects.filter(at__gte=day_start(start), at__lt=day_start(end + timedelta(days=1)))
    if not request.user.is_superuser:
        qs = qs.filter(document__ministry_id__in=ministry_ids(request.user, "admin"))
    qs = qs.select_related("user", "document", "document__ministry").order_by("at")
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="audit-{start}-to-{end}.csv"'
    w = csv.writer(resp)
    w.writerow(["time", "user", "action", "ministry", "document id", "holder", "detail", "ip"])
    for a in qs[:50000]:
        d = a.document
        w.writerow([_cell(x) for x in (a.at.strftime("%Y-%m-%d %H:%M:%S"), a.user.get_username() if a.user else "",
                                       a.action, d.ministry.name if d else "", d.pk if d else "",
                                       d.holder_name if d else "", a.detail, a.ip or "")])
    _audit(request, "audit_exported", None, f"{start} to {end}")
    return resp


@staff_required
@require_POST
def doc_serial(request, pk):
    """Record the number pre-printed on the security paper this certificate was printed on."""
    doc = get_object_or_404(visible_documents(request.user), pk=pk)
    if not has_role(request.user, doc.ministry_id, "issuer") or doc.status != Document.Status.ACTIVE:
        raise PermissionDenied
    from .paper import record_print
    error = record_print(doc, request.POST.get("serial", ""), request.user)
    if error:
        messages.error(request, error)
    else:
        _audit(request, "serial_recorded", doc, doc.data.get("paper_serial", ""))
        messages.success(request, "Paper serial recorded.")
    return redirect("portal:doc_detail", pk=doc.pk)


@staff_required
def guide(request):
    from .guide import build_guide_pdf, get_guide
    lang = request.GET.get("lang") or ("en" if request.COOKIES.get("plang") == "en" else "so")
    lang = "en" if lang == "en" else "so"
    if request.GET.get("pdf"):
        resp = HttpResponse(build_guide_pdf(lang), content_type="application/pdf")
        resp["Content-Disposition"] = 'inline; filename="staff-guide-%s.pdf"' % lang
        return resp
    return render(request, "portal/guide.html", {"g": get_guide(lang), "lang": lang})


@staff_required
def doc_receipt(request, pk):
    doc = get_object_or_404(visible_documents(request.user), pk=pk)
    if not (doc.data or {}).get("fee_paid"):
        raise Http404("No fee recorded on this document.")
    _audit(request, "receipt", doc)
    resp = HttpResponse(build_receipt_pdf(doc), content_type="application/pdf")
    resp["Content-Disposition"] = f'inline; filename="receipt-{doc.pk}.pdf"'
    return resp


@staff_required
def alerts(request):
    if not _is_admin_somewhere(request.user):
        raise PermissionDenied
    from .alerts import compute_alerts
    items = compute_alerts(request.user)
    for a in items:  # "portal:doc_detail:12" -> a real link
        link = a["link"]
        try:
            if link.count(":") == 2:
                ns, name, arg = link.split(":")
                a["url"] = reverse(f"{ns}:{name}", args=[arg])
            elif link:
                a["url"] = reverse(link)
        except Exception:
            a["url"] = ""
    return render(request, "portal/alerts.html", {"items": items, "email_to": os.environ.get("ALERT_EMAIL", "")})


@csrf_exempt
@ratelimit(key="ip", rate="10/h", block=True)
def alerts_cron(request):
    """Scheduler hook (same token as the backup): e-mails today's alerts to ALERT_EMAIL, if any."""
    expected = os.environ.get("BACKUP_TOKEN", "")
    header = request.META.get("HTTP_AUTHORIZATION", "")
    if not expected or not header.startswith("Bearer ") or not hmac.compare_digest(header[7:].strip(), expected):
        raise Http404
    from .alerts import compute_alerts
    items = compute_alerts(None)
    sent = False
    to = [a.strip() for a in os.environ.get("ALERT_EMAIL", "").split(",") if a.strip()]
    if items and to:
        from .mailer import send_alert_mail
        body = "\n\n".join(f"[{a['level'].upper()}] {a['title']}\n{a['detail']}" for a in items)
        sent, error = send_alert_mail("Verification system alerts: %d item(s)" % len(items), body, to)
        if error:
            return JsonResponse({"alerts": len(items), "sent": False, "error": error})
    return JsonResponse({"alerts": len(items), "sent": sent})


@staff_required
def translations(request):
    """Somali review page: a Somali speaker can correct or add portal texts without touching code."""
    if not request.user.is_superuser:
        raise PermissionDenied
    from . import lang as L
    if request.method == "POST":
        changed = 0
        if request.POST.get("action") == "import" and request.FILES.get("file"):
            raw = request.FILES["file"].read().decode("utf-8-sig", "replace")
            for row in csv.reader(io.StringIO(raw)):
                if len(row) >= 2 and row[0].strip() and row[0].strip().lower() != "english":
                    en, so = row[0].strip(), row[1].strip()
                    if so != (L.overrides().get(en) or L.SO.get(en, "")):
                        L.save_override(request.user, en, so)
                        changed += 1
        else:
            for key, en in request.POST.items():
                if key.startswith("en_"):
                    so = request.POST.get("so_" + key[3:], "").strip()
                    current = L.overrides().get(en) or L.SO.get(en, "")
                    if so != current:
                        L.save_override(request.user, en, so)
                        changed += 1
            new_en, new_so = request.POST.get("new_en", "").strip(), request.POST.get("new_so", "").strip()
            if new_en and new_so:
                L.save_override(request.user, new_en, new_so)
                changed += 1
        messages.success(request, f"{changed} text(s) saved. Pages switch to the new wording within 30 seconds.")
        return redirect("portal:translations")
    ov = L.overrides(force=True)
    q = request.GET.get("q", "").strip().lower()
    rows = sorted(({"en": en, "so": ov.get(en, so), "edited": en in ov} for en, so in L.SO.items()),
                  key=lambda r: r["en"].lower())
    extra = [{"en": en, "so": so, "edited": True} for en, so in ov.items() if en not in L.SO]
    rows = extra + rows
    if q:
        rows = [r for r in rows if q in r["en"].lower() or q in r["so"].lower()]
    if request.GET.get("csv"):
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = 'attachment; filename="somali-texts.csv"'
        resp.write("\ufeff")
        w = csv.writer(resp)
        w.writerow(["english", "somali"])
        for r in rows:
            w.writerow([r["en"], r["so"]])
        return resp
    return render(request, "portal/translations.html", {"rows": rows[:400], "total": len(rows), "q": request.GET.get("q", "")})


# ---------------------------------------------------------------- staff accounts (replaces the raw admin screens)
ROLE_NAMES = {"issuer": "Issuer", "approver": "Approver", "admin": "Admin"}


def _manageable_users(actor):
    """Staff the actor may manage: super admins manage everyone except other super admins; an organisation
    admin manages people who work only in organisations that admin runs."""
    from django.contrib.auth import get_user_model
    from ministries.models import Membership
    from .access import all_ministry_ids
    scope = ministry_ids(actor, "admin")
    users = (get_user_model().objects.filter(memberships__ministry_id__in=scope, is_superuser=False)
             .distinct().order_by("username"))
    if actor.is_superuser:
        return users, scope
    allowed = set(all_ministry_ids(actor, "admin"))
    ok = [u.pk for u in users if {m.ministry_id for m in u.memberships.all()} <= allowed]
    return users.filter(pk__in=ok), scope


def _staff_context(actor):
    if not _is_admin_somewhere(actor):
        raise PermissionDenied
    users, scope = _manageable_users(actor)
    return users, scope, {
        "ministries": Ministry.objects.filter(pk__in=scope, is_active=True).order_by("name"),
        "roles": [(k, v) for k, v in ROLE_NAMES.items() if k != "admin" or actor.is_superuser],
    }


def _clean_email(value):
    from django.core.validators import validate_email
    value = value.strip()
    if value:
        try:
            validate_email(value)
        except ValidationError:
            raise ValueError("That e-mail address does not look right.")
    return value


def _role_choice(request, ctx):
    ministry = get_object_or_404(ctx["ministries"], pk=request.POST.get("ministry"))
    role = request.POST.get("role")
    if role not in dict(ctx["roles"]):
        raise ValueError("Choose a role you are allowed to give.")
    return ministry, role


@staff_required
def staff(request):
    if request.method == "POST":
        return staff_new(request)
    users, scope, ctx = _staff_context(request.user)
    q = request.GET.get("q", "").strip()[:60]
    if q:
        users = users.filter(Q(username__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q))
    with_2fa = set(TotpDevice.objects.filter(confirmed=True).values_list("user_id", flat=True))
    rows = [{"u": u, "roles": [m for m in u.memberships.all() if m.ministry_id in scope], "mfa": u.pk in with_2fa}
            for u in users.prefetch_related("memberships__ministry")]
    return render(request, "portal/staff.html", {"rows": rows, "q": q})


@staff_required
def staff_new(request):
    from django.contrib.auth import get_user_model
    from ministries.models import Membership
    import secrets

    users, scope, ctx = _staff_context(request.user)
    if request.method == "POST":
        User = get_user_model()
        username = request.POST.get("username", "").strip().lower()
        try:
            ministry, role = _role_choice(request, ctx)
            if not re.fullmatch(r"[a-z0-9._-]{3,30}", username):
                raise ValueError("Username: 3 to 30 letters, numbers, dot, dash or underscore.")
            if User.objects.filter(username=username).exists():
                raise ValueError("That username is already taken.")
            email = _clean_email(request.POST.get("email", ""))
        except ValueError as exc:
            messages.error(request, str(exc))
        else:
            password = secrets.token_urlsafe(9)
            with transaction.atomic():
                user = User.objects.create_user(username, email, password,
                                                first_name=request.POST.get("first_name", "").strip()[:60],
                                                last_name=request.POST.get("last_name", "").strip()[:60])
                Membership.objects.create(user=user, ministry=ministry, role=role)
                _audit(request, "staff_created", detail=f"{username} {role} @ {ministry.name}")
            return render(request, "portal/staff_password.html", {"person": user, "new_password": password, "created": True})
    return render(request, "portal/staff_new.html", {**ctx, "typed": request.POST})


@staff_required
def staff_edit(request, pk):
    from ministries.models import Membership
    import secrets

    users, scope, ctx = _staff_context(request.user)
    user = get_object_or_404(users, pk=pk)
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "details":
                email = _clean_email(request.POST.get("email", ""))
                user.first_name = request.POST.get("first_name", "").strip()[:60]
                user.last_name = request.POST.get("last_name", "").strip()[:60]
                user.email = email
                user.save(update_fields=["first_name", "last_name", "email"])
                _audit(request, "staff_details_changed", detail=user.username)
                messages.success(request, "Saved.")
            elif action == "reset":
                password = secrets.token_urlsafe(9)
                user.set_password(password)
                user.save(update_fields=["password"])
                _audit(request, "staff_password_reset", detail=user.username)
                return render(request, "portal/staff_password.html", {"person": user, "new_password": password})
            elif action == "reset_2fa":
                TotpDevice.objects.filter(user=user).delete()
                _audit(request, "staff_2fa_reset", detail=user.username)
                messages.success(request, f"Two-factor login reset for {user.username}. They set it up again at next sign-in.")
            elif action == "toggle":
                if user.pk == request.user.pk:
                    raise ValueError("You cannot switch off your own account.")
                user.is_active = not user.is_active
                user.save(update_fields=["is_active"])
                _audit(request, "staff_active" if user.is_active else "staff_disabled", detail=user.username)
                messages.success(request, f"{user.username} is now {'active' if user.is_active else 'switched off'}.")
            elif action == "add_role":
                ministry, role = _role_choice(request, ctx)
                Membership.objects.get_or_create(user=user, ministry=ministry, role=role)
                _audit(request, "staff_role_added", detail=f"{user.username} {role} @ {ministry.name}")
                messages.success(request, "Role added.")
            elif action == "remove_role":
                m = get_object_or_404(Membership, pk=request.POST.get("membership"), user=user, ministry_id__in=scope)
                _audit(request, "staff_role_removed", detail=f"{user.username} {m.role} @ {m.ministry.name}")
                m.delete()
                messages.success(request, "Role removed.")
                if not _manageable_users(request.user)[0].filter(pk=user.pk).exists():  # that was their last role
                    return redirect("portal:staff")
        except ValueError as exc:
            messages.error(request, str(exc))
        return redirect("portal:staff_edit", pk=user.pk)
    return render(request, "portal/staff_edit.html", {
        **ctx, "person": user, "is_self": user.pk == request.user.pk,
        "memberships": user.memberships.filter(ministry_id__in=scope).select_related("ministry"),
        "mfa": TotpDevice.objects.filter(user=user, confirmed=True).exists()})


@login_required
def ping(request):
    """Keeps the session alive when the person clicks "Stay signed in" (the request itself renews the idle timer)."""
    return HttpResponse(status=204)


# ---------------------------------------------------------------- the signed-in person's own profile and settings
def _device_name(agent):
    """"Chrome on Windows" from a browser's user-agent text; good enough to recognise your own sign-ins."""
    browser = next((name for mark, name in (("Edg", "Edge"), ("OPR/", "Opera"), ("SamsungBrowser", "Samsung Internet"),
                                            ("Firefox/", "Firefox"), ("Chrome/", "Chrome"), ("Safari/", "Safari"))
                    if mark in agent), "")
    system = next((name for mark, name in (("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"),
                                           ("Windows", "Windows"), ("Mac OS", "Mac"), ("Linux", "Linux"))
                   if mark in agent), "")
    return ", ".join(p for p in (browser, system) if p) or "-"


@staff_required
def profile(request):
    user = request.user
    can_rename = user.is_superuser  # approvers' names are shown on certificates, so other staff ask an admin
    typed = {"first_name": user.first_name, "last_name": user.last_name, "email": user.email}
    if request.method == "POST":
        typed["email"] = request.POST.get("email", "").strip()[:254]
        if can_rename:
            typed["first_name"] = request.POST.get("first_name", "").strip()[:60]
            typed["last_name"] = request.POST.get("last_name", "").strip()[:60]
        try:
            _clean_email(typed["email"])
        except ValueError as exc:
            messages.error(request, str(exc))
        else:
            for field, value in typed.items():
                setattr(user, field, value)
            user.save(update_fields=list(typed))
            _audit(request, "profile_changed", detail=user.get_username())
            messages.success(request, "Saved.")
            return redirect("portal:profile")
    log = AuditLog.objects.filter(user=user, action__in=("login", "login_new_device")).order_by("-at", "-pk")[:8]
    return render(request, "portal/profile.html", {
        "typed": typed, "can_rename": can_rename,
        "memberships": user.memberships.filter(ministry__is_active=True).select_related("ministry").order_by("ministry__name"),
        "sign_ins": [{"at": a.at, "ip": a.ip, "device": _device_name(a.detail), "new": a.action == "login_new_device"}
                     for a in log]})


@staff_required
def account_settings(request):
    return render(request, "portal/settings.html", {
        "plang": request.GET.get("plang") or request.COOKIES.get("plang", "en"),
        "mfa": TotpDevice.objects.filter(user=request.user, confirmed=True).exists()})


# ---------------------------------------------------------------- printing queue and lost paper register
@staff_required
def print_queue(request):
    from .paper import record_print
    docs = visible_documents(request.user).filter(status=Document.Status.ACTIVE, is_legacy=False)
    if request.method == "POST":
        done, problems = 0, []
        for doc in docs.filter(pk__in=[p for p in request.POST.getlist("doc") if p.isdigit()]):
            if not has_role(request.user, doc.ministry_id, "issuer"):
                continue
            serial = request.POST.get(f"serial_{doc.pk}", "")
            err = record_print(doc, serial, request.user)
            if err:
                problems.append(f"{doc.holder_name}: {err}")
            else:
                _audit(request, "printed", doc, doc.data.get("paper_serial", ""))
                done += 1
        if done:
            messages.success(request, f"{done} certificate(s) marked as printed.")
        for text in problems[:5]:
            messages.error(request, text)
        return redirect("portal:print_queue")
    waiting = [d for d in docs.order_by("issued_at")[:400] if not (d.data or {}).get("printed_at")]
    printed = [d for d in docs.order_by("-issued_at")[:400] if (d.data or {}).get("printed_at")][:50]
    return render(request, "portal/print_queue.html", {"waiting": waiting, "printed": printed})


@staff_required
def paper_register(request):
    from . import paper
    if not _is_admin_somewhere(request.user):
        raise PermissionDenied
    scope = ministry_ids(request.user, "admin")
    orgs = Ministry.objects.filter(pk__in=scope, is_active=True).order_by("name")
    if request.method == "POST":
        ip = request.META.get("REMOTE_ADDR")
        action = request.POST.get("action")
        try:
            org = orgs.filter(pk=request.POST.get("ministry")).first()
            if action == "clear":
                paper.clear_lost(request.user, request.POST.get("entry", "0"), ip)
                messages.success(request, "Marked as found. Certificates on those sheets are no longer flagged.")
            elif action == "stock":
                if org is None:
                    raise ValueError("Choose an organisation.")
                paper.add_stock(request.user, request.POST.get("first", ""), request.POST.get("last", ""), org.pk,
                                request.POST.get("note", ""), ip)
                messages.success(request, "Batch recorded. From now on only sheets in a recorded batch can be used for "
                                          f"{org.name}.")
            elif action == "unstock":
                paper.remove_stock(request.user, request.POST.get("batch", "0"), ip)
                messages.success(request, "Batch removed.")
            else:
                paper.add_lost(request.user, request.POST.get("first", ""), request.POST.get("last", ""),
                               request.POST.get("note", ""), org.pk if org else None, ip)
                messages.warning(request, "Added to the lost paper register. Any certificate already printed on these "
                                          "sheets is flagged below and on its public verification page.")
        except (ValueError, TypeError) as exc:
            messages.error(request, str(exc))
        return redirect("portal:paper_register")
    entries = []
    for e in paper.lost_entries(force=True):
        if e["ministry"] is None or e["ministry"] in scope:
            entries.append({**e, "docs": paper.affected_documents(e),
                            "org": Ministry.objects.filter(pk=e["ministry"]).first() if e["ministry"] else None})
    stock = [{"org": o, "batches": paper.stock_summary(o.pk)} for o in orgs]
    return render(request, "portal/paper_register.html", {"entries": entries, "stock": stock, "orgs": orgs})


# ---------------------------------------------------------------- organisations (replaces the raw admin screens)
def _save_organisation(request, org=None):
    """Create or update an organisation from the form. Raises ValueError with a message for the person."""
    from django.utils.text import slugify
    from ministries.groups import LOCAL_PREFIX
    from .paper import set_org_prefix
    name = request.POST.get("name", "").strip()[:200]
    color = request.POST.get("primary_color", "").strip() or "#0b5d3b"
    logo = request.FILES.get("logo")
    if len(name) < 3:
        raise ValueError("Give the organisation a name.")
    if Ministry.objects.filter(name__iexact=name).exclude(pk=org.pk if org else None).exists():
        raise ValueError("An organisation with that name already exists.")
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise ValueError("Colour must look like #0b5d3b.")
    if logo and (logo.size > 2 * 1024 * 1024 or logo.content_type not in ("image/png", "image/jpeg")):
        raise ValueError("Logo must be a PNG or JPEG under 2 MB.")
    creating = org is None
    if creating:
        base = slugify(name)[:45] or "organisation"  # the slug column holds 50 characters
        local = request.POST.get("kind") == "local" and not base.startswith(LOCAL_PREFIX)
        org = Ministry(slug=(LOCAL_PREFIX if local else "") + base)
        if Ministry.objects.filter(slug=org.slug).exists():
            raise ValueError("An organisation with that name already exists.")
    else:
        org.is_active = request.POST.get("is_active") == "on"
    org.name, org.primary_color = name, color
    org.signatory_title = request.POST.get("signatory_title", "").strip()[:150]
    org.contact_info = request.POST.get("contact_info", "").strip()[:200]
    if logo:
        org.logo = logo
    with transaction.atomic():  # a refused paper prefix must not leave the rest half saved
        org.save()
        set_org_prefix(request.user, org.pk, request.POST.get("serial_prefix", ""), request.META.get("REMOTE_ADDR"))
        _audit(request, "organisation_created" if creating else "organisation_updated",
               detail=f"{name} ({org.slug})" if creating else name)
    return org


@staff_required
def organisations(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    if request.method == "POST":
        return organisation_new(request)
    from ministries.groups import LOCAL, current_section, group_of
    from .paper import org_prefixes
    section, prefixes = current_section.get(), org_prefixes(force=True)
    rows = [{"o": o, "prefix": prefixes.get(o.pk, ""),
             "group": "Local Government" if group_of(o.slug) == LOCAL else "Ministry"}
            for o in Ministry.objects.order_by("name") if section == "all" or group_of(o.slug) == section]
    return render(request, "portal/organisations.html", {"rows": rows})


@staff_required
def organisation_new(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    if request.method == "POST":
        try:
            org = _save_organisation(request)
        except ValueError as exc:
            messages.error(request, str(exc))
        else:
            from ministries.groups import local_slugs
            local_slugs(force=True)
            messages.success(request, f"{org.name} created. Add its staff on the Staff page, and its document types under Design.")
            return redirect("portal:organisations")
    p = request.POST
    return render(request, "portal/organisation_form.html", {
        "creating": True, "kind": p.get("kind", ""), "f": {
            "name": p.get("name", ""), "signatory_title": p.get("signatory_title", ""),
            "contact_info": p.get("contact_info", ""), "serial_prefix": p.get("serial_prefix", ""),
            "primary_color": p.get("primary_color") or "#1f4fb5"}})


@staff_required
def organisation_edit(request, pk):
    if not request.user.is_superuser:
        raise PermissionDenied
    from .paper import org_prefixes
    org = get_object_or_404(Ministry, pk=pk)
    if request.method == "POST":
        try:
            _save_organisation(request, org)
            messages.success(request, "Saved.")
            return redirect("portal:organisations")
        except ValueError as exc:
            messages.error(request, str(exc))
        return redirect("portal:organisation_edit", pk=pk)
    return render(request, "portal/organisation_form.html", {
        "creating": False, "org": org, "f": {
            "name": org.name, "signatory_title": org.signatory_title, "contact_info": org.contact_info,
            "serial_prefix": org_prefixes(force=True).get(org.pk, ""), "primary_color": org.primary_color}})


@staff_required
def report_outcome(request, pk):
    """Close a public report with an outcome the reporter can read on the follow-up page."""
    rep = get_object_or_404(Report.objects.filter(document__in=visible_documents(request.user)), pk=pk)
    if request.method != "POST" or not has_role(request.user, rep.document.ministry_id, "admin"):
        raise PermissionDenied
    from verify.reports import OUTCOMES, save_outcome
    code = request.POST.get("outcome", "")
    if code not in OUTCOMES:
        messages.error(request, "Choose an outcome.")
        return redirect("portal:reports")
    save_outcome(rep, request.user, code, request.POST.get("note", ""), request.META.get("REMOTE_ADDR"))
    _audit(request, "report_closed", rep.document, f"{code}: {rep.reason[:80]}")
    messages.success(request, "Report closed. The reporter can now see the outcome.")
    return redirect("portal:reports")


@staff_required
def posters(request):
    orgs = Ministry.objects.filter(pk__in=ministry_ids(request.user), is_active=True).order_by("name")
    return render(request, "portal/posters.html", {"orgs": orgs})


@staff_required
def poster_pdf(request, pk):
    from documents.poster import build_poster_pdf
    org = get_object_or_404(Ministry.objects.filter(pk__in=ministry_ids(request.user)), pk=pk)
    resp = HttpResponse(build_poster_pdf(org), content_type="application/pdf")
    resp["Content-Disposition"] = f'inline; filename="verify-poster-{org.slug}.pdf"'
    return resp


@staff_required
def api_access(request):
    """Read-only statistics keys for other agencies (full integration keys are still made by a super admin in the admin)."""
    import secrets
    from api.auth import STATS_PREFIX
    from api.models import ApiKey, hash_key
    if not _is_admin_somewhere(request.user):
        raise PermissionDenied
    scope = ministry_ids(request.user, "admin")
    orgs = Ministry.objects.filter(pk__in=scope, is_active=True).order_by("name")
    raw = None
    if request.method == "POST":
        if request.POST.get("action") == "create":
            org = get_object_or_404(orgs, pk=request.POST.get("ministry"))
            label = request.POST.get("name", "").strip()[:80]
            if len(label) < 3:
                messages.error(request, "Say who the key is for, e.g. Statistics Office.")
            else:
                raw = "pv_" + secrets.token_urlsafe(32)
                ApiKey.objects.create(ministry=org, name=STATS_PREFIX + label, prefix=raw[:10], key_hash=hash_key(raw))
                _audit(request, "api_key_created", detail=f"{label} @ {org.name}")
        else:
            key = get_object_or_404(ApiKey.objects.filter(ministry_id__in=scope, name__startswith=STATS_PREFIX),
                                    pk=request.POST.get("key"))
            key.is_active = not key.is_active
            key.save(update_fields=["is_active"])
            _audit(request, "api_key_active" if key.is_active else "api_key_disabled", detail=key.name[:80])
            return redirect("portal:api_access")
    keys = ApiKey.objects.filter(ministry_id__in=scope, name__startswith=STATS_PREFIX).select_related("ministry")
    return render(request, "portal/api_access.html", {
        "keys": keys, "orgs": orgs, "raw": raw, "prefix": STATS_PREFIX, "base": settings.VERIFY_BASE_URL})
