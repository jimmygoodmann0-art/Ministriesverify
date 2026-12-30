import hashlib
import re
import secrets
from pathlib import Path

from django.http import Http404, HttpResponse, JsonResponse
from django.templatetags.static import static
from django.shortcuts import redirect, render
from django_ratelimit.decorators import ratelimit

from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404

from documents.models import Document, DocumentType
from documents.signing import check_code, make_token, normalize_short, parse_token
from .i18n import STRINGS, get_lang
from .models import Report, ScanLog


def _page(request, template, ctx=None, status=200):
    lang = get_lang(request)
    resp = render(request, template, {"t": STRINGS[lang], "lang": lang, **(ctx or {})}, status=status)
    if request.GET.get("lang") in STRINGS:
        resp.set_cookie("lang", lang, max_age=60 * 60 * 24 * 365, samesite="Lax")
    return resp


def _log(request, result, document=None):
    ScanLog.objects.create(
        document=document,
        result=result,
        ip=request.META.get("REMOTE_ADDR"),
        user_agent=request.META.get("HTTP_USER_AGENT", "")[:300],
    )


def _paper_alert(doc):
    """True when the certificate was printed on a sheet that is now on the lost / stolen paper register."""
    serial = ((doc.data or {}).get("paper_serial") if doc else "") or ""
    if not serial:
        return False
    try:
        from portal.paper import lost_entry_for
        return lost_entry_for(serial, doc.ministry_id) is not None
    except Exception:
        return False


def _result(request, state, doc=None, message="", token="", status=200):
    t = STRINGS[get_lang(request)]
    return _page(request, "verify/result.html", {
        "state": state, "doc": doc, "message": message, "token": token,
        "banner": t[state.lower()],
        "security_code": check_code(doc) if doc else "",
        "brand": _brand(doc),
        "cert": _cert(doc),
        "deceased_on": _fmt_iso((doc.data or {}).get("deceased_on")) if doc else "",
        "paper_alert": _paper_alert(doc),
    }, status=status)


def _paper_alert(doc):
    """True when the sheet this certificate was printed on was later reported lost or stolen."""
    serial = (doc.data or {}).get("paper_serial") if doc else ""
    if not serial:
        return False
    try:
        from portal.paper import lost_entry_for
        return lost_entry_for(serial, doc.ministry_id) is not None
    except Exception:
        return False


def _fmt_iso(value):
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", str(value or ""))
    return f"{m.group(3)}/{m.group(2)}/{m.group(1)}" if m else ""


def _cert(doc):
    """Certificate-style view model for documents whose design is style="certificate" (e.g. birth certificates)."""
    if doc is None:
        return None
    k = doc.doc_type.layout_config or {}
    if doc.doc_type.layout != "letter" or k.get("style") != "certificate":
        return None
    from documents.render import DEFAULT_CERT_ROWS, _cert_value
    hidden = set(k.get("public_hide") or [])
    emblem = k.get("emblem") or ""
    if not (emblem and re.fullmatch(r"[\w-]+", emblem)
            and (Path(__file__).resolve().parent / "static" / "verify" / f"{emblem}.png").exists()):
        emblem = ""
    sig = [p.strip() for p in re.split(r"\s*/\s*|\n", k.get("signature_label") or doc.ministry.signatory_title or "") if p.strip()]
    approver = ""
    if doc.approved_by:
        approver = doc.approved_by.get_full_name() or doc.approved_by.get_username()
    return {
        "title_so": k.get("title_so") or doc.doc_type.name,
        "title_en": k.get("title_en") or "",
        "left": k.get("header_left") or [], "right": k.get("header_right") or [],
        "emblem": emblem,
        "rows": [(label, _cert_value(doc, key)) for label, key in (k.get("rows") or DEFAULT_CERT_ROWS)
                 if key == "@name" or key not in hidden],
        "place": k.get("issue_place") or "",
        "signatory": sig, "approver": approver,
        "copy_no": str((doc.data or {}).get("copy_no") or "").strip()[:3],
        "photo": bool(k.get("cert_photo")),
    }


def _brand(doc):
    """The ministry's colour on its own documents' verify page."""
    color = getattr(getattr(doc, "ministry", None), "primary_color", "") if doc else ""
    return color if re.fullmatch(r"#[0-9a-fA-F]{6}", color or "") else "#0b5d3b"


def home(request):
    return _page(request, "verify/home.html")


@ratelimit(key="ip", rate="30/m", block=True)
def lookup(request):
    """Manual entry for when a QR will not scan: accepts a full link or just the code."""
    raw = request.GET.get("code", "").strip()
    short = normalize_short(raw)
    if short:  # the 12-character code printed under the QR
        doc = Document.objects.filter(short_code=short).exclude(status=Document.Status.DRAFT).first()
        if doc is None:
            _log(request, ScanLog.Result.NOT_FOUND)
            return _page(request, "verify/home.html", {"bad_code": True})
        return redirect("verify", token=make_token(doc.public_id))
    token = raw.rsplit("/v/", 1)[-1].split("?")[0].strip().strip("/") if raw else ""
    if not token or "/" in token:
        return _page(request, "verify/home.html", {"bad_code": bool(raw)})
    return redirect("verify", token=token)


@ratelimit(key="ip", rate="30/m", block=True)
def verify(request, token):
    t = STRINGS[get_lang(request)]
    public_id = parse_token(token)
    if public_id is None:
        _log(request, ScanLog.Result.BAD_SIGNATURE)
        return _result(request, "INVALID", message=t["invalid_text"], status=404)

    doc = (Document.objects.select_related("ministry", "doc_type")
           .filter(public_id=public_id).first())
    if doc is None or doc.effective_status == "NOT_ISSUED":
        _log(request, ScanLog.Result.NOT_FOUND)
        return _result(request, "INVALID", message=t["invalid_text"], status=404)

    state = doc.effective_status  # VALID / EXPIRED / REVOKED
    _log(request, ScanLog.Result[state], doc)
    return _result(request, state, doc=doc, token=token)


@ratelimit(key="ip", rate="10/m", block=True)
def check_file(request):
    t = STRINGS[get_lang(request)]
    if request.method != "POST" or "file" not in request.FILES:
        return _page(request, "verify/check_file.html")
    upload = request.FILES["file"]
    if upload.size > 10 * 1024 * 1024:
        return _page(request, "verify/check_file.html", {"error": t["too_large"]})
    h = hashlib.sha256()
    for chunk in upload.chunks():
        h.update(chunk)
    doc = (Document.objects.select_related("ministry", "doc_type")
           .filter(file_hash=h.hexdigest()).first())
    if doc is None:
        _log(request, ScanLog.Result.NOT_FOUND)
        return _result(request, "INVALID", message=t["file_mismatch"], status=404)
    state = doc.effective_status
    _log(request, ScanLog.Result[state], doc)
    return _result(request, state, doc=doc)


@ratelimit(key="ip", rate="5/h", block=True)
def report(request, token):
    public_id = parse_token(token)
    doc = (Document.objects.select_related("ministry", "doc_type")
           .filter(public_id=public_id, status__in=[Document.Status.ACTIVE, Document.Status.REVOKED, Document.Status.SUPERSEDED]).first()
           if public_id else None)
    if doc is None:
        raise Http404
    ctx = {"doc": doc, "token": token}
    if request.method == "POST":
        reason = request.POST.get("reason", "").strip()[:1000]
        if reason:
            rep = Report.objects.create(document=doc, reason=reason, ip=request.META.get("REMOTE_ADDR"),
                                        contact=request.POST.get("contact", "").strip()[:150])
            from .reports import make_reference
            ctx["reference"] = make_reference(rep)
            from api.webhooks import emit
            emit("report.created", doc, {"reason": reason})
            ctx["sent"] = True
    return _page(request, "verify/report.html", ctx)


# ---------- phone scanner (installable web app) ----------
def scanner(request):
    lang = get_lang(request)
    keys = ["valid", "expired", "revoked", "superseded", "invalid", "issued_by", "document", "holder", "expires",
            "no_expiry", "security_code", "scan_next", "scan_checking", "scan_nocam", "scan_offline", "legacy_note",
            "superseded_note", "invalid_text", "scan_history", "scan_clear", "home_find"]
    t = STRINGS[lang]
    return _page(request, "verify/scan.html", {"ui": {k: t[k] for k in keys}})


def _doc_from_scan(raw):
    """QR text (full link) or the typed short code -> Document or None. Signature is checked before any lookup."""
    raw = (raw or "").strip()
    if "/v/" in raw:
        token = raw.rsplit("/v/", 1)[-1].split("?")[0].split("#")[0].strip("/")
        public_id = parse_token(token)
        if public_id is None:
            return None, ScanLog.Result.BAD_SIGNATURE
        doc = Document.objects.select_related("ministry", "doc_type").filter(public_id=public_id).first()
    else:
        short = normalize_short(raw)
        doc = (Document.objects.select_related("ministry", "doc_type").filter(short_code=short).first()
               if short else None)
    if doc is None or doc.effective_status == "NOT_ISSUED":
        return None, ScanLog.Result.NOT_FOUND
    return doc, None


@ratelimit(key="ip", rate="60/m", block=True)
def scan_check(request):
    t = STRINGS[get_lang(request)]
    doc, failure = _doc_from_scan(request.GET.get("code", ""))
    if doc is None:
        _log(request, failure)
        return JsonResponse({"state": "INVALID", "label": t["invalid"], "message": t["invalid_text"]}, status=404)
    state = doc.effective_status
    _log(request, ScanLog.Result[state], doc)
    return JsonResponse({
        "state": state, "label": t[state.lower()], "ministry": doc.ministry.name, "document": doc.doc_type.name,
        "holder": doc.holder_name, "issued": doc.issued_at.strftime("%d %b %Y") if doc.issued_at else "",
        "expires": doc.expires_at.strftime("%d %b %Y") if doc.expires_at else "",
        "security_code": check_code(doc), "legacy": doc.is_legacy,
        "photo": doc.photo.url if doc.photo else "", "brand": _brand(doc),
    })


def manifest(request):
    return JsonResponse({
        "name": "Document Verification Scanner", "short_name": "Verify", "start_url": "/scan/", "scope": "/",
        "display": "standalone", "background_color": "#ffffff", "theme_color": "#162B4D",
        "icons": [{"src": static("verify/icon-192.png"), "sizes": "192x192", "type": "image/png"},
                  {"src": static("verify/icon-512.png"), "sizes": "512x512", "type": "image/png"}],
    }, content_type="application/manifest+json")


def service_worker(request):
    js = """const CACHE = 'verify-shell-v2';
const QR = 'https://cdnjs.cloudflare.com/ajax/libs/jsQR/1.4.0/jsQR.min.js';
self.addEventListener('install', e => { self.skipWaiting(); e.waitUntil(caches.open(CACHE).then(c => Promise.all([c.add('/scan/'), c.add(new Request(QR, {mode: 'no-cors'})).catch(() => {})]))); });
self.addEventListener('activate', e => e.waitUntil(clients.claim()));
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.url === QR) { e.respondWith(caches.match(e.request).then(r => r || fetch(e.request))); return; }
  if (e.request.method === 'GET' && u.pathname === '/scan/') {
    e.respondWith(fetch(e.request).then(r => { const c = r.clone(); caches.open(CACHE).then(x => x.put(e.request, c)); return r; })
                  .catch(() => caches.match(e.request)));
  }
});
"""
    resp = HttpResponse(js, content_type="application/javascript")
    resp["Service-Worker-Allowed"] = "/"
    return resp


def signing_certificate(request):
    """Public certificate that signs issued PDFs, so verifiers can choose to trust it."""
    from documents.pdfsign import public_certificate_pem
    try:
        pem = public_certificate_pem()
    except Exception:
        raise Http404
    resp = HttpResponse(pem, content_type="application/x-pem-file")
    resp["Content-Disposition"] = 'attachment; filename="document-signing-certificate.pem"'
    return resp


# ---------- online applications (public) ----------
TRACK_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def _applications_user():
    """Owner of applications that came in from the public: an inactive account that cannot sign in."""
    User = get_user_model()
    user, created = User.objects.get_or_create(username="online-applications", defaults={"is_active": False})
    if created:
        user.set_unusable_password()
        user.save(update_fields=["password"])
    return user


def _apply_types():
    return (DocumentType.objects.filter(layout_config__public_apply=True, ministry__is_active=True)
            .select_related("ministry").order_by("ministry__name", "name"))


@ratelimit(key="ip", rate="30/m", block=True)
def apply_home(request):
    from ministries.groups import local_slugs
    types = list(_apply_types())
    local = [t for t in types if t.ministry.slug in local_slugs()]
    return _page(request, "verify/apply_home.html", {
        "types": types, "local_types": local, "ministry_types": [t for t in types if t not in local]})


def _apply_steps(form):
    """The application form in short steps: up to four questions at a time, then the phone number."""
    names = [n for n in form.fields if n not in ("website", "x_contact_phone")]
    steps = [{"kind": "more" if i else "details", "fields": [form[n] for n in names[i:i + 4]]}
             for i in range(0, len(names), 4)]
    if "x_contact_phone" in form.fields:
        steps.append({"kind": "contact", "fields": [form["x_contact_phone"]]})
    return steps


def _tracking_code(typed):
    """Accepts the number however it was typed: small letters, spaces, or without APP-."""
    compact = re.sub(r"[^A-Z0-9]", "", typed.upper())
    if len(compact) == 11 and compact.startswith("APP"):
        compact = compact[3:]
    return f"APP-{compact}" if len(compact) == 8 else typed.strip().upper()


@ratelimit(key="ip", rate="8/h", method="POST", block=True)
def apply_form(request, type_id):
    from .forms import PublicApplyForm
    dt = get_object_or_404(_apply_types(), pk=type_id)
    form = PublicApplyForm(dt, request.POST or None)
    if request.method == "POST" and form.is_valid():
        tracking = "APP-" + "".join(secrets.choice(TRACK_ALPHABET) for _ in range(8))
        data = form.build_data()
        data.update(tracking_no=tracking, online_application="received")
        doc = Document.objects.create(ministry=dt.ministry, doc_type=dt, created_by=_applications_user(),
                                      holder_name=form.cleaned_data["holder_name"], data=data)
        from portal.models import AuditLog
        AuditLog.objects.create(user=None, action="application", document=doc, detail=tracking,
                                ip=request.META.get("REMOTE_ADDR") or None)
        return _page(request, "verify/apply_done.html", {"doc_type": dt, "tracking": tracking})
    return _page(request, "verify/apply_form.html", {"form": form, "doc_type": dt, "steps": _apply_steps(form)})


@ratelimit(key="ip", rate="20/m", block=True)
def track(request):
    code = request.GET.get("code", "").strip()[:40]
    code = _tracking_code(code) if code else ""
    ctx = {"code": code}
    if code:
        doc = (Document.objects.filter(data__tracking_no=code).select_related("ministry", "doc_type").first())
        if doc is None:
            ctx["state"] = "notfound"
        else:
            app = (doc.data or {}).get("online_application", "")
            if doc.status == Document.Status.REVOKED:
                ctx["state"] = "cancelled"
            elif doc.status in (Document.Status.ACTIVE, Document.Status.SUPERSEDED):
                ctx["state"] = "ready"
            elif app == "rejected":
                ctx["state"] = "rejected"
                ctx["note"] = (doc.data or {}).get("application_note", "")
            elif app == "received":
                ctx["state"] = "received"
            else:
                ctx["state"] = "preparing"
            ctx["doc"] = doc
            ctx["progress"] = {"received": 1, "preparing": 2, "ready": 3}.get(ctx["state"])
    return _page(request, "verify/track.html", ctx)


def stats(request):
    """Public, anonymous totals: how many documents were issued and how many checks were made. No personal data."""
    from datetime import timedelta
    from django.core.cache import cache
    from django.db.models import Count
    from django.db.models.functions import TruncMonth
    from django.utils import timezone

    data = cache.get("public_stats_v2")
    if data is None:
        now = timezone.now()
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        issued = Document.objects.exclude(status=Document.Status.DRAFT)
        since = (month_start - timedelta(days=150)).replace(day=1)
        by_month = {r["m"].strftime("%Y-%m"): r["n"] for r in
                    issued.filter(issued_at__gte=since).annotate(m=TruncMonth("issued_at"))
                    .values("m").annotate(n=Count("id"))}
        checks_month = {r["m"].strftime("%Y-%m"): r["n"] for r in
                        ScanLog.objects.filter(scanned_at__gte=since).annotate(m=TruncMonth("scanned_at"))
                        .values("m").annotate(n=Count("id"))}
        months, y, m = [], month_start.year, month_start.month
        for _ in range(6):
            months.append(f"{y}-{m:02d}")
            m -= 1
            if m == 0:
                y, m = y - 1, 12
        months.reverse()
        rows = [{"label": k, "issued": by_month.get(k, 0), "checks": checks_month.get(k, 0)} for k in months]
        peak = max([r["issued"] for r in rows] + [r["checks"] for r in rows] + [1])
        for r in rows:
            r["issued_w"] = round(100 * r["issued"] / peak)
            r["checks_w"] = round(100 * r["checks"] / peak)
        from ministries.groups import local_slugs
        by_type_all = list(issued.values("ministry__name", "ministry__slug", "doc_type__name")
                           .annotate(n=Count("id")).order_by("-n"))
        by_type = [dict(r, group="local" if r["ministry__slug"] in local_slugs() else "ministries")
                   for r in by_type_all[:20]]
        checks = ScanLog.objects.all()
        total_checks = checks.count()
        data = {
            "issued_total": issued.count(),
            "issued_30": issued.filter(issued_at__gte=now - timedelta(days=30)).count(),
            "checks_total": total_checks,
            "checks_30": checks.filter(scanned_at__gte=now - timedelta(days=30)).count(),
            "valid_pct": round(100 * checks.filter(result=ScanLog.Result.VALID).count() / total_checks) if total_checks else 0,
            "by_type": by_type,
            "local_total": sum(r["n"] for r in by_type_all if r["ministry__slug"] in local_slugs()),
            "ministry_total": sum(r["n"] for r in by_type_all if r["ministry__slug"] not in local_slugs()),
            "months": rows,
            "as_of": now,
        }
        cache.set("public_stats_v2", data, 600)
    return _page(request, "verify/stats.html", data)


def _h(text):
    return hashlib.sha256(text.encode()).hexdigest()[:20]


@ratelimit(key="ip", rate="6/h", block=True)
def scan_offline_list(request):
    """Compact list for the offline scanner: hashes of document IDs and short codes with the state, expiry and the
    security code. It holds no names. IDs are random 128-bit values, so the list cannot be used to guess records."""
    from django.core.cache import cache
    data = cache.get("offline_list_v1")
    if data is None:
        items = []
        qs = Document.objects.exclude(status=Document.Status.DRAFT).select_related("doc_type")
        for d in qs.iterator(chunk_size=500):
            items.append([_h(d.public_id.hex), _h(d.short_code or ""), d.status[0].upper(),
                          d.expires_at.strftime("%Y-%m-%d") if d.expires_at else "", check_code(d)])
        data = {"generated": timezone_now_iso(), "items": items}
        cache.set("offline_list_v1", data, 600)
    return JsonResponse(data)


def timezone_now_iso():
    from django.utils import timezone
    return timezone.now().isoformat(timespec="seconds")


@ratelimit(key="ip", rate="30/h", block=True)
def report_status(request):
    """Follow-up page: the person who reported a fake enters the reference number and sees the outcome."""
    from .reports import OUTCOMES, get_outcome, parse_reference
    ctx = {"ref": "", "found": False, "checked": False}
    ref = (request.GET.get("ref") or "").strip()[:40]
    if ref:
        ctx.update(ref=ref, checked=True)
        pk = parse_reference(ref)
        rep = Report.objects.select_related("document__doc_type", "document__ministry").filter(pk=pk).first() if pk else None
        if rep:
            out = get_outcome(rep)
            so = get_lang(request) == "so"
            ctx.update(found=True, rep=rep, closed=rep.status == Report.Status.CLOSED,
                       outcome=(OUTCOMES[out[0]][1 if so else 0] if out else ""), note=out[1] if out else "")
    return _page(request, "verify/report_status.html", ctx)
