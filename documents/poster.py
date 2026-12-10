"""A4 "Verify your certificate" notice for office walls: Somali on top, English below, one big QR to the public site."""
import io

from django.conf import settings
from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from .render import draw_qr


def _wrap(c, text, font, size, width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if c.stringWidth(trial, font, size) <= width:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    return lines + ([cur] if cur else [])


def build_poster_pdf(org):
    W, H = A4
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    brand = HexColor(org.primary_color if org.primary_color else "#1f4fb5")
    c.setFillColor(brand)
    c.rect(0, H - 52 * mm, W, 52 * mm, stroke=0, fill=1)
    logo_w = 0
    try:
        if org.logo:
            from reportlab.lib.utils import ImageReader
            with org.logo.open("rb") as f:
                img = ImageReader(io.BytesIO(f.read()))
            c.setFillColor(white)
            c.roundRect(14 * mm, H - 44 * mm, 36 * mm, 36 * mm, 4 * mm, stroke=0, fill=1)
            c.drawImage(img, 16 * mm, H - 42 * mm, 32 * mm, 32 * mm, preserveAspectRatio=True, anchor="c", mask="auto")
            logo_w = 40 * mm
    except Exception:
        logo_w = 0
    c.setFillColor(white)
    c.setFont("Helvetica-Bold", 22)
    y = H - 27 * mm
    for line in _wrap(c, org.name, "Helvetica-Bold", 22, W - 28 * mm - logo_w)[:2]:
        c.drawString(14 * mm + logo_w, y, line)
        y -= 9 * mm

    c.setFillColor(brand)
    c.setFont("Helvetica-Bold", 38)
    c.drawCentredString(W / 2, H - 78 * mm, "HUBI SHAHAADADAADA")
    c.setFont("Helvetica-Bold", 30)
    c.setFillColor(HexColor("#333333"))
    c.drawCentredString(W / 2, H - 92 * mm, "Verify your certificate")

    url = settings.VERIFY_BASE_URL
    size = 95 * mm
    draw_qr(c, url, (W - size) / 2, H - 200 * mm, size)
    c.setFillColor(brand)
    c.setFont("Helvetica-Bold", 15)
    c.drawCentredString(W / 2, H - 208 * mm, url.split("://", 1)[-1])

    c.setFillColor(HexColor("#222222"))
    steps = [("1. Iskaan garee QR-ka ku yaal shahaadadaada, ama ku qor lambarka gaaban bogga.",
              "1. Scan the QR on your certificate, or type its short code on the website."),
             ("2. Hubi in magaca iyo xogta ay isku mid yihiin.",
              "2. Check that the name and details match the paper."),
             ("3. Haddii aad shaki qabto, riix \"U sheeg dukumeentigan inuu shaki leeyahay\".",
              "3. If in doubt, use \"Report this document as suspicious\" on the result page.")]
    y = H - 222 * mm
    for so, en in steps:
        c.setFont("Helvetica-Bold", 12)
        for line in _wrap(c, so, "Helvetica-Bold", 12, W - 40 * mm):
            c.drawString(20 * mm, y, line)
            y -= 5.5 * mm
        c.setFont("Helvetica", 11)
        c.setFillColor(HexColor("#555555"))
        for line in _wrap(c, en, "Helvetica", 11, W - 40 * mm):
            c.drawString(20 * mm, y, line)
            y -= 5 * mm
        c.setFillColor(HexColor("#222222"))
        y -= 2.5 * mm
    if org.contact_info:
        c.setFont("Helvetica", 10)
        c.setFillColor(HexColor("#555555"))
        c.drawCentredString(W / 2, 12 * mm, f"Questions / Su'aalo: {org.contact_info}")
    c.showPage()
    c.save()
    return buf.getvalue()
