"""Things staff should look at. Computed on demand from existing tables; nothing is stored.

compute_alerts(user) is scoped to the user's ministries (system-wide checks need a super admin);
compute_alerts(None) is the whole system, used by the daily e-mail.
"""
import os
from datetime import timedelta

from django.db import connection
from django.db.models import Count
from django.utils import timezone

from documents.models import Document
from verify.models import Report, ScanLog

from .models import AuditLog


def _db_size_mb():
    if connection.vendor != "postgresql":
        return None
    try:
        with connection.cursor() as cur:
            cur.execute("SELECT pg_database_size(current_database())")
            return cur.fetchone()[0] / 1048576
    except Exception:
        return None


def compute_alerts(user=None):
    """List of dicts: level ("high"|"medium"|"info"), title, detail, link (portal url name or "")."""
    from .access import visible_documents
    now = timezone.now()
    docs = Document.objects.all() if user is None else visible_documents(user)
    system = user is None or user.is_superuser
    out = []

    def add(level, title, detail, link=""):
        out.append({"level": level, "title": title, "detail": detail, "link": link})

    open_reports = Report.objects.filter(status=Report.Status.OPEN, document__in=docs).count()
    if open_reports:
        add("high", f"{open_reports} public report(s) of a suspicious document waiting",
            "Someone used the verify page to report a document. Review and close each report.", "portal:reports")

    if system:
        hour = now - timedelta(hours=1)
        for row in (AuditLog.objects.filter(action="login_failed", at__gte=hour).values("ip")
                    .annotate(n=Count("id")).filter(n__gte=10).order_by("-n")[:3]):
            add("high", f"{row['n']} failed sign-ins from {row['ip'] or 'one address'} in the last hour",
                "Possible password guessing. Check the Security page; turn on two-factor login for all staff.", "portal:security")
        day = now - timedelta(hours=24)
        for row in (ScanLog.objects.filter(scanned_at__gte=day, document__isnull=True).values("ip")
                    .annotate(n=Count("id")).filter(n__gte=15).order_by("-n")[:3]):
            add("medium", f"{row['n']} unknown or forged codes checked from {row['ip'] or 'one address'} in 24 hours",
                "Someone may be testing fake certificates. Look at Reports and the audit log.", "portal:security")
        last_backup = AuditLog.objects.filter(action__in=["backup_downloaded", "backup_cron"]).order_by("-at").first()
        if last_backup is None or last_backup.at < now - timedelta(days=2):
            add("high", "No backup in the last 2 days",
                "Set BACKUP_TOKEN and the GitHub backup workflow, or download a backup from Health now.", "portal:health")
        size = _db_size_mb()
        try:
            limit = float(os.environ.get("DB_LIMIT_MB", "500"))
        except ValueError:
            limit = 500.0
        if size is not None and size > 0.8 * limit:
            add("high" if size > 0.95 * limit else "medium", f"Database is {size:.0f} MB of {limit:.0f} MB",
                "Free databases stop accepting writes when full. Upgrade the plan or move photos and PDFs to a disk.", "portal:health")

    try:
        from .paper import affected_documents, lost_entries
        mine = set(docs.values_list("pk", flat=True))
        hit = sum(1 for e in lost_entries() for d in affected_documents(e) if d.pk in mine)
        if hit:
            add("high", f"{hit} certificate(s) printed on paper reported lost or stolen",
                "Check each one with the holder and revoke any that are not genuine.", "portal:paper_register")
    except Exception:
        pass
    try:
        from ministries.models import Ministry
        from .access import ministry_ids
        from .paper import stock_summary
        low = int(os.environ.get("PAPER_LOW_STOCK", "50"))
        for m in Ministry.objects.filter(pk__in=set(docs.values_list("ministry_id", flat=True)) | set(
                ministry_ids(user, "admin") if user else []), is_active=True):
            batches = stock_summary(m.pk)
            if batches and sum(b["left"] for b in batches) < low:
                add("medium", f"{m.name}: only {sum(b['left'] for b in batches)} sheets of security paper left",
                    "Order more paper and record the new batch on the Lost paper register page.", "portal:paper_register")
    except Exception:
        pass
    waiting_print = docs.filter(status=Document.Status.ACTIVE, is_legacy=False).exclude(data__has_key="printed_at").count()
    if waiting_print >= 20:
        add("info", f"{waiting_print} approved certificates are waiting to be printed", "Open the printing queue.", "portal:print_queue")
    hot = (ScanLog.objects.filter(scanned_at__gte=now - timedelta(hours=24), document__in=docs)
           .values("document_id").annotate(n=Count("id")).filter(n__gte=30).order_by("-n")[:3])
    for row in hot:
        add("medium", f"One document was checked {row['n']} times in 24 hours",
            "This is unusual and can mean a copied certificate is being used in many places.", "portal:doc_detail:%s" % row["document_id"])

    waiting = docs.filter(status=Document.Status.DRAFT, data__online_application="received",
                          created_at__lt=now - timedelta(days=3)).count()
    if waiting:
        add("medium", f"{waiting} online application(s) waiting more than 3 days",
            "Applicants can see their application as 'received'. Accept or reject them.", "portal:applications")
    stuck = (docs.filter(status=Document.Status.DRAFT, created_at__lt=now - timedelta(days=7))
             .exclude(data__online_application="received").count())
    if stuck:
        add("info", f"{stuck} draft(s) older than 7 days not yet approved",
            "Approve them or delete the drafts.", "portal:doc_list")
    soon = docs.filter(status=Document.Status.ACTIVE, expires_at__gte=now,
                       expires_at__lt=now + timedelta(days=14)).count()
    if soon:
        add("info", f"{soon} document(s) expire within 14 days", "Remind holders to renew.", "portal:expiring")
    order = {"high": 0, "medium": 1, "info": 2}
    return sorted(out, key=lambda a: order[a["level"]])
