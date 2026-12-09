"""Automatic registry numbers, e.g. GAR-BC-2026-000123.

Switched on per document type in layout_config: {"auto_number": {"key": "registration_no", "prefix": "GAR-BC"}}.
The number is assigned when the document is approved (so drafts that are deleted never leave gaps) and the sequence
restarts each year. A document that already has a number (typed by staff, or copied by a reissue) keeps it.
No database table is needed: the next number is the highest existing one + 1, with the ministry row locked so two
approvals at the same moment cannot receive the same number.
"""
import re

from django.utils import timezone


def assign_number(doc):
    """Put the next registry number into doc.data. Call inside transaction.atomic(), before doc.save()."""
    conf = (doc.doc_type.layout_config or {}).get("auto_number") or {}
    key, prefix = conf.get("key"), conf.get("prefix")
    if not key or not prefix or doc.is_legacy or (doc.data or {}).get(key):
        return None
    if not re.fullmatch(r"\w+", key):
        return None
    from ministries.models import Ministry
    from .models import Document
    Ministry.objects.select_for_update().get(pk=doc.ministry_id)  # one approval at a time per ministry
    year = (doc.issued_at or timezone.now()).year
    head = f"{prefix}-{year}-"
    pattern = re.compile(re.escape(head) + r"(\d+)")
    existing = (Document.objects.filter(ministry_id=doc.ministry_id, doc_type_id=doc.doc_type_id,
                                        **{f"data__{key}__startswith": head})
                .values_list("data", flat=True))
    best = 0
    for data in existing:
        m = pattern.fullmatch(str((data or {}).get(key, "")))
        if m:
            best = max(best, int(m.group(1)))
    number = f"{head}{best + 1:06d}"
    doc.data = {**(doc.data or {}), key: number}
    return number
