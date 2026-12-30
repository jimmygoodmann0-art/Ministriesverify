"""Plain words for what staff see: one wording per status, and proper labels instead of internal field names."""
from datetime import date

STATUS_LABELS = {
    "VALID": "Valid", "EXPIRED": "Expired", "REVOKED": "Revoked", "SUPERSEDED": "Replaced",
    "NOT_ISSUED": "Awaiting approval", "NOT_FOUND": "Unknown code", "BAD_SIGNATURE": "Forged code",
}
APPLICATION_LABELS = {"received": "Application received", "rejected": "Application rejected"}

# Short names for fields whose form label carries instructions, and for fields the system adds itself.
SYSTEM_LABELS = {
    "contact_phone": "Contact phone",
    "registration_no": "Registration number", "tracking_no": "Tracking number", "paper_serial": "Paper serial",
    "printed_at": "Printed", "printed_by": "Printed by", "copy_no": "Duplicate copy number",
    "application_note": "Reason given to the applicant", "deceased_on": "Recorded as deceased",
}
# Bookkeeping that means nothing to staff (the pages show it in their own words where it matters).
HIDDEN = ("online_application", "accepted_by", "death_doc")


def status_label(code):
    return STATUS_LABELS.get(code, str(code).replace("_", " ").capitalize())


def field_label(doc_type, key):
    if key in SYSTEM_LABELS:
        return SYSTEM_LABELS[key]
    spec = (doc_type.fields_schema or {}).get(key)
    if isinstance(spec, dict) and spec.get("label"):
        return spec["label"]
    return key.replace("_", " ").capitalize()


def _readable(value):
    text = str(value)
    if len(text) >= 10 and text[4:5] == "-" and text[7:8] == "-" and (len(text) == 10 or text[10] in "T "):
        try:
            d = date.fromisoformat(text[:10])
        except ValueError:
            return value
        return f"{d.day} {d:%b %Y}"
    return value


def labelled_items(doc, skip=()):
    """[(label, value)] for a document's data, in the order the form asks for them."""
    data = doc.data or {}
    order = [k for k in (doc.doc_type.fields_schema or {}) if k in data]
    order += [k for k in data if k not in order]
    return [(field_label(doc.doc_type, k), _readable(data[k])) for k in order if k not in HIDDEN and k not in skip]
