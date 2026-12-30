"""Security-paper control: printing queue records, stock per organisation, and the lost / stolen paper register.

No database tables are added. A printed certificate stores printed_at, printed_by and paper_serial in Document.data.
Register rows are audit-log rows (append-only, dated, backed up with the database):
  action "paper_lost"           detail "FIRST|LAST|note|ministry id"   (ministry id empty = every organisation)
  action "paper_lost_cleared"   detail "<id of the paper_lost row>"    (the sheets were found)
  action "paper_stock"          detail "FIRST|LAST|ministry id|note"   (a batch of sheets received)
  action "paper_prefix"         detail "<ministry id>|PREFIX"          (the serial letters this organisation's paper starts with; latest row wins)
  action "paper_stock_removed"  detail "<id of the paper_stock row>"   (entered by mistake)
"""
import re
import time

from django.utils import timezone

from documents.models import Document
from .models import AuditLog

SERIAL_RE = re.compile(r"[A-Z0-9-]{3,40}")
_cache = {"at": 0.0, "data": [], "stock_at": 0.0, "stock": []}


def clean_serial(value):
    return re.sub(r"\s+", "", str(value or "")).upper()


def split_serial(serial):
    """'AB-000123' -> ('AB-', 123, 6); None when there is no trailing number."""
    m = re.fullmatch(r"(.*?)(\d+)", serial)
    return (m.group(1), int(m.group(2)), len(m.group(2))) if m else None


def _cleared(action):
    return set(AuditLog.objects.filter(action=action).values_list("detail", flat=True))


def lost_entries(force=False):
    if not force and time.time() - _cache["at"] < 30:
        return _cache["data"]
    cleared = _cleared("paper_lost_cleared")
    out = []
    for row in AuditLog.objects.filter(action="paper_lost").select_related("user").order_by("-at"):
        if str(row.pk) in cleared:
            continue
        parts = row.detail.split("|")
        parts += [""] * (4 - len(parts))
        out.append({"id": row.pk, "first": parts[0], "last": parts[1] or parts[0], "note": parts[2],
                    "ministry": int(parts[3]) if parts[3].isdigit() else None, "at": row.at,
                    "by": row.user.get_username() if row.user_id else ""})
    _cache["at"], _cache["data"] = time.time(), out
    return out


def stock_batches(force=False):
    if not force and time.time() - _cache["stock_at"] < 30:
        return _cache["stock"]
    removed = _cleared("paper_stock_removed")
    out = []
    for row in AuditLog.objects.filter(action="paper_stock").select_related("user").order_by("-at"):
        if str(row.pk) in removed:
            continue
        parts = row.detail.split("|") + [""] * 4
        a, b = split_serial(parts[0]), split_serial(parts[1] or parts[0])
        if not (a and b):
            continue
        out.append({"id": row.pk, "first": parts[0], "last": parts[1] or parts[0], "prefix": a[0], "lo": a[1], "hi": b[1],
                    "width": a[2], "ministry": int(parts[2]) if parts[2].isdigit() else None, "note": parts[3],
                    "at": row.at, "by": row.user.get_username() if row.user_id else ""})
    _cache["stock_at"], _cache["stock"] = time.time(), out
    return out


def entry_matches(entry, serial):
    a, b = split_serial(entry["first"]), split_serial(entry["last"])
    s = split_serial(serial)
    if a and b and s and a[0] == b[0] == s[0]:
        return a[1] <= s[1] <= b[1]
    return serial in (entry["first"], entry["last"])


def lost_entry_for(serial, ministry_id=None):
    """The register entry covering this sheet, if any. Entries tied to one organisation only apply to it."""
    serial = clean_serial(serial)
    if not serial:
        return None
    for e in lost_entries():
        if e["ministry"] not in (None, ministry_id) and ministry_id is not None:
            continue
        if entry_matches(e, serial):
            return e
    return None


def affected_documents(entry):
    """Certificates already printed on paper that is now reported lost or stolen."""
    prefix = (split_serial(entry["first"]) or (entry["first"],))[0]
    qs = Document.objects.filter(data__paper_serial__startswith=prefix).select_related("ministry", "doc_type")
    if entry["ministry"]:
        qs = qs.filter(ministry_id=entry["ministry"])
    return [d for d in qs[:2000] if entry_matches(entry, clean_serial((d.data or {}).get("paper_serial")))]


def _parse_range(first, last):
    first, last = clean_serial(first), clean_serial(last or first)
    if not (SERIAL_RE.fullmatch(first) and SERIAL_RE.fullmatch(last)):
        raise ValueError("Serials: letters, numbers and dashes only, 3 to 40 characters.")
    a, b = split_serial(first), split_serial(last)
    if first != last:
        if not (a and b and a[0] == b[0] and a[1] <= b[1]):
            raise ValueError("For a range both serials need the same letters and the last number must not be smaller.")
        if b[1] - a[1] >= 100000:
            raise ValueError("A range can cover at most 100,000 sheets.")
    return first, last


def add_lost(user, first, last, note, ministry_id=None, ip=None):
    first, last = _parse_range(first, last)
    note = note.replace("|", "/").strip()[:150]
    AuditLog.objects.create(user=user, action="paper_lost", ip=ip, detail=f"{first}|{last}|{note}|{ministry_id or ''}")
    lost_entries(force=True)


def clear_lost(user, entry_id, ip=None):
    AuditLog.objects.create(user=user, action="paper_lost_cleared", detail=str(int(entry_id)), ip=ip)
    lost_entries(force=True)


def add_stock(user, first, last, ministry_id, note="", ip=None):
    first, last = _parse_range(first, last)
    if not split_serial(first):
        raise ValueError("A batch needs serials that end in a number, e.g. A0001000 to A0001999.")
    note = note.replace("|", "/").strip()[:100]
    AuditLog.objects.create(user=user, action="paper_stock", ip=ip, detail=f"{first}|{last}|{ministry_id}|{note}")
    stock_batches(force=True)


def remove_stock(user, batch_id, ip=None):
    AuditLog.objects.create(user=user, action="paper_stock_removed", detail=str(int(batch_id)), ip=ip)
    stock_batches(force=True)


def in_stock(serial, ministry_id):
    """None when the organisation has recorded no batches (no rule applies); else True / False."""
    batches = [b for b in stock_batches() if b["ministry"] == ministry_id]
    if not batches:
        return None
    s = split_serial(clean_serial(serial))
    return bool(s) and any(b["prefix"] == s[0] and b["lo"] <= s[1] <= b["hi"] for b in batches)


def stock_summary(ministry_id):
    """Per batch: sheets received, printed on, reported lost and not printed, and still in the cabinet."""
    docs = Document.objects.filter(ministry_id=ministry_id, data__has_key="paper_serial")
    used = {}
    for d in docs.iterator(chunk_size=500):
        s = split_serial(clean_serial((d.data or {}).get("paper_serial")))
        if s:
            used.setdefault(s[0], set()).add(s[1])
    lost = [e for e in lost_entries() if e["ministry"] in (None, ministry_id)]
    rows = []
    for b in (x for x in stock_batches() if x["ministry"] == ministry_id):
        total = b["hi"] - b["lo"] + 1
        printed = {n for n in used.get(b["prefix"], set()) if b["lo"] <= n <= b["hi"]}
        lost_nums = set()
        for e in lost:
            fa, la = split_serial(e["first"]), split_serial(e["last"])
            if fa and la and fa[0] == la[0] == b["prefix"]:
                lost_nums |= set(range(max(fa[1], b["lo"]), min(la[1], b["hi"]) + 1))
        lost_unused = len(lost_nums - printed)
        rows.append({**b, "total": total, "printed": len(printed), "lost": len(lost_nums), "lost_unused": lost_unused,
                     "left": max(0, total - len(printed) - lost_unused)})
    return rows


def record_print(doc, serial, user):
    """Save that this certificate was printed on this sheet. Returns an error text or None."""
    serial = clean_serial(serial)
    if not SERIAL_RE.fullmatch(serial):
        return "Serial: letters, numbers and dashes only, 3 to 40 characters."
    if lost_entry_for(serial, doc.ministry_id):
        return (f"Serial {serial} is on the lost or stolen register. Do not use this sheet; "
                "tell the registrar or an admin at once.")
    problem = prefix_error(serial, doc.ministry_id)
    if problem:
        return problem
    if in_stock(serial, doc.ministry_id) is False:
        return f"Serial {serial} is not in a batch recorded for {doc.ministry.name}. Check the number on the sheet."
    if Document.objects.filter(ministry=doc.ministry, data__paper_serial=serial).exclude(pk=doc.pk).exists():
        return f"Serial {serial} is already recorded on another certificate. Check the stock."
    doc.data = {**(doc.data or {}), "paper_serial": serial, "printed_at": timezone.now().isoformat(timespec="seconds"),
                "printed_by": user.get_username()}
    doc.save(update_fields=["data"])
    return None


def org_prefixes(force=False):
    """{ministry id: serial prefix} from the latest "paper_prefix" row of each organisation."""
    if not force and time.time() - _cache.get("pre_at", 0.0) < 30:
        return _cache["pre"]
    out = {}
    for detail in AuditLog.objects.filter(action="paper_prefix").order_by("at", "pk").values_list("detail", flat=True):
        mid, _, pre = detail.partition("|")
        if mid.isdigit():
            out[int(mid)] = pre
    _cache["pre_at"], _cache["pre"] = time.time(), out
    return out


def prefix_error(serial, ministry_id):
    """Why this serial cannot belong to the organisation's own paper, or None."""
    prefix = org_prefixes().get(ministry_id, "")
    if prefix and not clean_serial(serial).startswith(prefix):
        return f"Serial {serial} does not start with {prefix}, this organisation's paper prefix. Serials must start with {prefix}."
    return None


def set_org_prefix(user, ministry_id, prefix, ip=None):
    """Record the serial prefix of an organisation's security paper (empty = no rule). Raises ValueError if invalid."""
    prefix = clean_serial(prefix)
    if prefix and not re.fullmatch(r"[A-Z0-9-]{1,20}", prefix):
        raise ValueError("Paper prefix: letters, numbers and dashes only, up to 20 characters.")
    if org_prefixes(force=True).get(ministry_id, "") == prefix:
        return
    if prefix and any(p and mid != ministry_id and (p.startswith(prefix) or prefix.startswith(p))
                      for mid, p in org_prefixes().items()):
        raise ValueError(f"Paper prefix {prefix} overlaps with another organisation's prefix. Choose a different one.")
    AuditLog.objects.create(user=user, action="paper_prefix", detail=f"{ministry_id}|{prefix}", ip=ip)
    org_prefixes(force=True)
