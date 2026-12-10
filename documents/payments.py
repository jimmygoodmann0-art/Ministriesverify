"""Mobile-money payment records and receipts.

Payments are recorded on the document (data keys payment_method, payment_ref, fee_paid, receipt_no); the system does
not talk to EVC Plus / Zaad / eDahab itself. Staff copy the transaction ID from the payer's SMS or the merchant app.
Reusing one transaction ID on a second document is blocked.
"""
import io
import re

from reportlab.lib.colors import HexColor, black
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

METHODS = ("EVC Plus", "Zaad", "eDahab", "Cash", "Other")


def clean_ref(value):
    return re.sub(r"\s+", "", str(value or "")).upper()[:40]


def method_name(value):
    v = re.sub(r"[^a-z]", "", str(value or "").lower())
    for m in METHODS:
        if re.sub(r"[^a-z]", "", m.lower()) == v:
            return m
    if v in ("evc", "hormuud", "evcplusmobile"):
        return "EVC Plus"
    return str(value or "").strip()[:20]


def find_payment_reuse(data, exclude_ids=()):
    """Another document already using this transaction ID (cash needs no ID)."""
    from .models import Document
    ref = clean_ref((data or {}).get("payment_ref"))
    if not ref or method_name((data or {}).get("payment_method")) == "Cash":
        return None
    for d in Document.objects.filter(data__has_key="payment_ref").exclude(pk__in=[i for i in exclude_ids if i])[:500]:
        if clean_ref((d.data or {}).get("payment_ref")) == ref:
            return d
    return None


def receipt_number(doc):
    d = doc.data or {}
    return str(d.get("receipt_no") or "").strip() or f"R-{doc.pk:06d}"


def build_receipt_pdf(doc):
    """Small A5 receipt. Not signed; it proves a payment was recorded, not that a document is valid."""
    d = doc.data or {}
    W, H = 148 * mm, 105 * mm
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(W, H))
    brand = HexColor(getattr(doc.ministry, "primary_color", "") or "#1f4fb5")
    c.setStrokeColor(brand)
    c.setLineWidth(1.2)
    c.rect(4 * mm, 4 * mm, W - 8 * mm, H - 8 * mm)
    c.setFillColor(brand)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(10 * mm, H - 14 * mm, doc.ministry.name[:60])
    c.setFont("Helvetica-Bold", 16)
    c.drawString(10 * mm, H - 24 * mm, "RECEIPT / SIIDAAYE")
    c.setFillColor(black)
    c.setFont("Helvetica", 9.5)
    rows = [
        ("Receipt No.", receipt_number(doc)),
        ("Received from", doc.holder_name),
        ("For", doc.doc_type.name),
        ("Amount (USD)", str(d.get("fee_paid") or "-")),
        ("Method", method_name(d.get("payment_method")) or "-"),
        ("Transaction ID", str(d.get("payment_ref") or "-")),
        ("Date", (doc.issued_at or doc.created_at).strftime("%d/%m/%Y") if (doc.issued_at or doc.created_at) else "-"),
    ]
    y = H - 36 * mm
    for k, v in rows:
        c.setFont("Helvetica-Bold", 9.5)
        c.drawString(10 * mm, y, k)
        c.setFont("Helvetica", 10.5)
        c.drawString(48 * mm, y, str(v)[:60])
        y -= 8 * mm
    c.setFont("Helvetica-Oblique", 7.5)
    c.setFillColor(HexColor("#555555"))
    c.drawString(10 * mm, 9 * mm, "This receipt records a payment. It is not the certificate; verify the certificate with its QR code.")
    c.showPage()
    c.save()
    return buf.getvalue()
