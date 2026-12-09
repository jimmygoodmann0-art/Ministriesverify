"""Links between a person's records (birth, marriage, death) without any new database table.

- A death certificate may carry `birth_certificate_no`; when it is issued the birth record is marked deceased
  (`deceased_on`), which the public verify page then shows. Revoking the death certificate clears the mark.
- A marriage certificate may carry `groom_birth_no` / `bride_birth_no`; the portal shows these links.
"""
from django.db.models import Q

from .models import Document

BIRTH = "Birth Certificate"
DEATH = "Death Certificate"
FORWARD = (("birth_certificate_no", "Birth record"), ("groom_birth_no", "Husband's birth record"),
           ("bride_birth_no", "Wife's birth record"))


def birth_by_number(number):
    number = str(number or "").strip()
    if not number:
        return None
    return (Document.objects.filter(doc_type__name=BIRTH, data__registration_no=number,
                                    status=Document.Status.ACTIVE).first())


def on_issued(doc):
    if doc.doc_type.name != DEATH:
        return
    birth = birth_by_number((doc.data or {}).get("birth_certificate_no"))
    died = (doc.data or {}).get("date_of_death")
    if birth and died:
        birth.data = {**(birth.data or {}), "deceased_on": died, "death_doc": doc.pk}
        birth.save(update_fields=["data"])


def on_revoked(doc):
    if doc.doc_type.name != DEATH:
        return
    for birth in Document.objects.filter(doc_type__name=BIRTH, data__death_doc=doc.pk):
        data = dict(birth.data or {})
        data.pop("deceased_on", None)
        data.pop("death_doc", None)
        birth.data = data
        birth.save(update_fields=["data"])


def linked_records(doc, visible):
    """[(label, Document)] for the portal detail page. `visible` is the user's visible-documents queryset."""
    out, seen = [], {doc.pk}
    for key, label in FORWARD:
        target = birth_by_number((doc.data or {}).get(key))
        if target and target.pk not in seen and visible.filter(pk=target.pk).exists():
            out.append((label, target))
            seen.add(target.pk)
    number = str((doc.data or {}).get("registration_no") or "").strip()
    if doc.doc_type.name == BIRTH and number:
        q = Q(data__birth_certificate_no=number) | Q(data__groom_birth_no=number) | Q(data__bride_birth_no=number)
        for other in visible.filter(q).exclude(status=Document.Status.DRAFT)[:10]:
            if other.pk not in seen:
                out.append((other.doc_type.name, other))
                seen.add(other.pk)
    return out
