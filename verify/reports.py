"""Reference numbers and outcomes for public "report a fake" submissions (no database change).

The reference is RPT-<number>-<4 character check>; the check is derived from the secret key, so references cannot be
guessed by counting. Outcomes are audit-log rows: action "report_outcome", detail "<report id>|<code>|<note>".
"""
import hashlib
import hmac
import re

from django.conf import settings
from django.utils import timezone

OUTCOMES = {
    "confirmed_fake": ("Confirmed. The document was not genuine and has been withdrawn.",
                       "La xaqiijiyay. Dukumeentigu ma ahayn mid dhab ah, waana la joojiyay."),
    "genuine": ("Checked. The document is genuine.", "La hubiyay. Dukumeentigu waa mid dhab ah."),
    "needs_info": ("We need more information. Please contact the office.",
                   "Waxaan u baahanahay macluumaad dheeraad ah. Fadlan la xiriir xafiiska."),
    "no_action": ("Reviewed. No further action is needed.", "La dib u eegay. Tallaabo dheeraad ah looma baahna."),
}


def _check(pk):
    mac = hmac.new(settings.SECRET_KEY.encode(), f"report:{pk}".encode(), hashlib.sha256).hexdigest()
    return mac[:4].upper()


def make_reference(report):
    return f"RPT-{report.pk:05d}-{_check(report.pk)}"


def parse_reference(text):
    m = re.fullmatch(r"RPT-?(\d{1,9})-?([0-9A-F]{4})", re.sub(r"\s+", "", str(text or "")).upper())
    if m and hmac.compare_digest(m.group(2), _check(int(m.group(1)))):
        return int(m.group(1))
    return None


def save_outcome(report, user, code, note, ip=None):
    from portal.models import AuditLog
    AuditLog.objects.create(user=user, action="report_outcome", document=report.document, ip=ip,
                            detail=f"{report.pk}|{code}|{note.strip()[:120]}")
    report.status = report.Status.CLOSED
    report.handled_by = user
    report.handled_at = timezone.now()
    report.save(update_fields=["status", "handled_by", "handled_at"])


def get_outcome(report):
    """(code, note) of the latest outcome, or None."""
    from portal.models import AuditLog
    row = (AuditLog.objects.filter(action="report_outcome", detail__startswith=f"{report.pk}|")
           .order_by("-at").first())
    if row is None:
        return None
    _, code, note = (row.detail.split("|", 2) + ["", ""])[:3]
    return (code, note) if code in OUTCOMES else None
