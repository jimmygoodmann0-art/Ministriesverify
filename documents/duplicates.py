"""Warn before issuing a second document for the same person.

Switched on per document type in layout_config: {"duplicate_keys": ["dob", "mother_name"]}.
Two documents are a possible duplicate when the holder name and all of those data fields match (ignoring
capital letters and extra spaces). Revoked and replaced documents are ignored.
"""
from .models import Document


def _norm(value):
    return " ".join(str(value or "").split()).lower()


def signature(doc_type, holder_name, data):
    """Comparable tuple for a document, or None when the type has no duplicate rule."""
    keys = (doc_type.layout_config or {}).get("duplicate_keys") or []
    name = _norm(holder_name)
    if not keys or not name:
        return None
    return (name, *[_norm((data or {}).get(k)) for k in keys])


def find_duplicates(doc_type, holder_name, data, exclude_ids=()):
    """Existing documents of the same type that look like the same person (at most 5)."""
    sig = signature(doc_type, holder_name, data)
    if sig is None:
        return []
    candidates = (Document.objects
                  .filter(ministry_id=doc_type.ministry_id, doc_type=doc_type, holder_name__iexact=holder_name.strip())
                  .exclude(status__in=[Document.Status.REVOKED, Document.Status.SUPERSEDED])
                  .exclude(pk__in=[i for i in exclude_ids if i]))
    found = []
    for d in candidates[:200]:
        if signature(doc_type, d.holder_name, d.data) == sig:
            found.append(d)
            if len(found) == 5:
                break
    return found
