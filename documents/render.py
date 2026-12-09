"""PDF generation: ID cards (CR80, 2 sides), A4 letters, and A4 print sheets of cards.

ReportLab only. The QR is drawn as vector so it prints sharp at any size.
PDFs use invariant=1 so identical input gives identical bytes (stable SHA-256).
Look and feel is controlled per document type by DocumentType.layout_config (see DEFAULT_CFG).
"""
import hashlib
import io
import math
from urllib.parse import urlparse

from django.core.files.base import ContentFile
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.colors import HexColor, black, white
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

from .signing import check_code, short_code_for, verify_url

CARD_SIZE = (85.6 * mm, 54 * mm)  # ISO/IEC 7810 ID-1 (CR80)
A4 = (210 * mm, 297 * mm)
LABEL_SIZE = (63.5 * mm, 38.1 * mm)  # standard 21-per-sheet A4 address label (e.g. Avery L7160)

DEFAULT_CFG = {
    # shared
    "accent_color": "",          # blank = ministry colour
    "show_logo": True,
    "footer_text": "",
    # ID card
    "card_style": "band",        # band | line
    "title_text": "",            # blank = ministry name
    "subtitle_text": "",         # blank = document type name
    "front_fields": "",          # comma-separated data keys, blank = first four
    "show_dates": True,
    "back_text": "",             # blank = default scan instructions
    # letter
    "letter_subtitle": "Puntland State of Somalia",
    "show_photo": True,
    "signature_label": "",       # blank = ministry signatory title
    "font_size": 11,
    "qr_side": "right",          # right | left
    # framed certificate (A4 landscape)
    "cert_head_so": "DOWLADDA PUNTLAND\nEE SOOMAALIYA",
    "cert_sub_so": "",           # italic lines under the Somali heading
    "cert_head_en": "PUNTLAND STATE OF SOMALIA",
    "cert_sub_en": "",           # blank = ministry name
    "cert_title_so": "SHAHAADADA",
    "cert_title_en": "CERTIFICATE",
    "cert_name_label": "Magaca Buuxa",
    "cert_sig_so": "",           # signatory title in Somali
    "cert_sig_en": "",           # blank = ministry signatory title
    "cert_date_label": "Taariikhda la bixiyay",
    "cert_number_label": "Diiwaangelinta No.",
    "cert_show_watermark": True,
    "cert_show_stamp": True,
    "cert_stamp_top": "PUNTLAND STATE OF SOMALIA",
    "cert_stamp_bottom": "",     # blank = ministry name
}


def cfg(doc_type):
    c = dict(DEFAULT_CFG)
    c.update(doc_type.layout_config or {})
    return c


# ---------- helpers ----------
def _color(ministry, k):
    for value in (k.get("accent_color"), ministry.primary_color, "#0b5d3b"):
        try:
            return HexColor(value)
        except Exception:
            continue


def _bytes(field, override=None):
    try:
        if override:
            return override
        if field and field.name:
            with field.storage.open(field.name, "rb") as f:
                return f.read()
    except Exception:
        pass
    return None


def _image(field, override=None):
    """ImageReader from bytes (design preview) or from the file storage; None if missing."""
    data = _bytes(field, override)
    try:
        return ImageReader(io.BytesIO(data)) if data else None
    except Exception:
        return None


def _faded(field, factor=0.08):
    """The logo as a very pale watermark (alpha scaled down)."""
    data = _bytes(field)
    if not data:
        return None
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(data)).convert("RGBA")
        alpha = im.getchannel("A").point(lambda a: int(a * factor))
        im.putalpha(alpha)
        out = io.BytesIO()
        im.save(out, "PNG")
        return ImageReader(io.BytesIO(out.getvalue()))
    except Exception:
        return None


def _fmt(dt):
    return dt.strftime("%d %b %Y") if dt else "-"


def _ref(doc):
    return str(doc.public_id).split("-")[0].upper()


def _short(doc):
    return getattr(doc, "short_code", None) or short_code_for(doc.public_id)


def draw_qr(c, url, x, y, size):
    """Vector QR (error correction M) on a white quiet-zone box."""
    pad = size * 0.06
    c.setFillColor(white)
    c.rect(x - pad, y - pad, size + 2 * pad, size + 2 * pad, stroke=0, fill=1)
    widget = QrCodeWidget(url, barLevel="M", barBorder=0)
    x0, y0, x1, y1 = widget.getBounds()
    d = Drawing(size, size, transform=[size / (x1 - x0), 0, 0, size / (y1 - y0), 0, 0])
    d.add(widget)
    renderPDF.draw(d, c, x, y)


def _fit_image(c, img, x, y, w, h):
    c.drawImage(img, x, y, w, h, preserveAspectRatio=True, anchor="c", mask="auto")


def _pattern(c, x, y, w, h, color):
    """Faint wave lines: hard to reproduce cleanly on a photocopy or phone screenshot."""
    c.saveState()
    c.setStrokeColor(color)
    c.setStrokeAlpha(0.12)
    c.setLineWidth(0.3)
    lines = 14
    for k in range(lines):
        p = c.beginPath()
        base = y + h * k / lines
        for i in range(0, int(w) + 1, 3):
            yy = base + 1.6 * mm * math.sin(i / 8.0 + k * 0.7)
            if i == 0:
                p.moveTo(x + i, yy)
            else:
                p.lineTo(x + i, yy)
        c.drawPath(p, stroke=1, fill=0)
    c.restoreState()


def _microprint(c, x, y, width, text, color):
    """Tiny repeating text. Looks like a line to the eye, solid blur when photocopied."""
    size = 2.0
    line = ""
    while stringWidth(line + text + " ", "Helvetica", size) < width:
        line += text + " "
    c.saveState()
    c.setFont("Helvetica", size)
    c.setFillColor(color)
    c.drawString(x, y, line)
    c.restoreState()


def _watermark(c, W, H, text="SAMPLE"):
    c.saveState()
    c.setFillColor(HexColor("#b42318"))
    c.setFillAlpha(0.18)
    c.setFont("Helvetica-Bold", min(W, H) * 0.22)
    c.translate(W / 2, H / 2)
    c.rotate(28)
    c.drawCentredString(0, 0, text)
    c.restoreState()


def _wrap(c, text, font, size, width, x, y, leading, color=black):
    c.setFont(font, size)
    c.setFillColor(color)
    for para in text.split("\n"):
        for line in simpleSplit(para, font, size, width) or [""]:
            c.drawString(x, y, line)
            y -= leading
    return y


# ---------- ID card ----------
def _card_front(c, doc, k):
    W, H = CARD_SIZE
    brand = _color(doc.ministry, k)
    logo = _image(doc.ministry.logo) if k["show_logo"] else None
    photo = _image(doc.photo, getattr(doc, "_preview_photo", None))
    title = (k["title_text"] or doc.ministry.name).upper()
    subtitle = k["subtitle_text"] or doc.doc_type.name

    _pattern(c, 0, 0, W, H - 13 * mm, brand)

    if k["card_style"] == "line":
        c.setFillColor(brand)
        c.rect(0, H - 1.6 * mm, W, 1.6 * mm, stroke=0, fill=1)
        tx = 3 * mm
        if logo:
            _fit_image(c, logo, 2.5 * mm, H - 11.5 * mm, 9 * mm, 9 * mm)
            tx = 13 * mm
        c.setFillColor(brand)
        c.setFont("Helvetica-Bold", 7.5)
        c.drawString(tx, H - 6.5 * mm, title[:44])
        c.setFillColor(HexColor("#444444"))
        c.setFont("Helvetica", 6.5)
        c.drawString(tx, H - 10.5 * mm, subtitle[:50])
    else:
        c.setFillColor(brand)
        c.rect(0, H - 13 * mm, W, 13 * mm, stroke=0, fill=1)
        tx = 3 * mm
        if logo:
            _fit_image(c, logo, 2 * mm, H - 11.5 * mm, 10 * mm, 10 * mm)
            tx = 14 * mm
        c.setFillColor(white)
        c.setFont("Helvetica-Bold", 7.5)
        c.drawString(tx, H - 6 * mm, title[:44])
        c.setFont("Helvetica", 6.5)
        c.drawString(tx, H - 10 * mm, subtitle[:50])

    if photo:
        _fit_image(c, photo, 3 * mm, 4 * mm, 24 * mm, 30 * mm)
    else:
        c.setStrokeColor(brand)
        c.rect(3 * mm, 4 * mm, 24 * mm, 30 * mm, stroke=1, fill=0)

    x, y = 31 * mm, H - 19 * mm
    c.setFillColor(black)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(x, y, doc.holder_name[:30])
    y -= 5 * mm
    data = doc.data or {}
    wanted = [s.strip() for s in k["front_fields"].split(",") if s.strip()] or \
        [key for key, _ in doc.doc_type.field_items() if key in data][:4]
    c.setFont("Helvetica", 6.5)
    for key in [w for w in wanted if w in data][:5]:
        c.setFillColor(HexColor("#555555"))
        c.drawString(x, y, str(key).replace("_", " ").title()[:16] + ":")
        c.setFillColor(black)
        c.drawString(x + 22 * mm, y, str(data[key])[:22])
        y -= 3.8 * mm
    if k["show_dates"]:
        for label, value in (("Issued:", _fmt(doc.issued_at)),
                             ("Expires:", _fmt(doc.expires_at) if doc.expires_at else "No expiry")):
            c.setFillColor(HexColor("#555555"))
            c.drawString(x, y, label)
            c.setFillColor(black)
            c.drawString(x + 22 * mm, y, value)
            y -= 3.8 * mm

    c.setFont("Helvetica", 5)
    c.setFillColor(HexColor("#555555"))
    c.drawRightString(W - 2 * mm, 3.2 * mm, f"Ref {_ref(doc)}   Security code {check_code(doc)}")
    _microprint(c, 2 * mm, 1.2 * mm, W - 4 * mm, f"{doc.ministry.slug.upper()} {_ref(doc)}", brand)


def _card_back(c, doc, k):
    W, H = CARD_SIZE
    brand = _color(doc.ministry, k)
    url = verify_url(doc)
    c.setFillColor(brand)
    c.rect(0, 0, W, 6 * mm, stroke=0, fill=1)
    c.setFillColor(white)
    c.setFont("Helvetica", 5.5)
    footer = k["footer_text"] or f"Verify only at {urlparse(url).netloc}"
    c.drawCentredString(W / 2, 2.2 * mm, footer[:90])

    qr = 28 * mm
    qx, qy = 5 * mm, 14.5 * mm
    draw_qr(c, url, qx, qy, qr)
    c.setFillColor(black)
    c.setFont("Helvetica-Bold", 6.5)
    c.drawCentredString(qx + qr / 2, qy - 4 * mm, _short(doc))
    c.setFont("Helvetica", 4.8)
    c.setFillColor(HexColor("#555555"))
    c.drawCentredString(qx + qr / 2, qy - 6.6 * mm, "If the QR will not scan, type this code")

    tx = 40 * mm
    c.setFillColor(black)
    c.setFont("Helvetica-Bold", 8)
    c.drawString(tx, H - 13 * mm, "Scan to verify")
    text = k["back_text"] or ("Scan this code with a phone camera. The page must show VALID and the same name, "
                              "photo and security code as this card. If not, do not accept this card.")
    _wrap(c, text, "Helvetica", 6.3, W - tx - 4 * mm, tx, H - 18 * mm, 3.4 * mm)


# ---------- A4 letter ----------
class _SafeDict(dict):
    def __missing__(self, key):
        return "{" + key + "}"


def _letter_body(doc):
    ctx = _SafeDict(doc.data or {})
    ctx["holder_name"] = doc.holder_name
    ctx["issued_at"] = _fmt(doc.issued_at)
    ctx["expires_at"] = _fmt(doc.expires_at) if doc.expires_at else "No expiry"
    text = doc.doc_type.body_template or "This is to certify the above-named holder under {holder_name}."
    try:
        return text.format_map(ctx)
    except (ValueError, IndexError):
        return text


def _letter(c, doc, k):
    W, H = A4
    brand = _color(doc.ministry, k)
    url = verify_url(doc)
    logo = _image(doc.ministry.logo) if k["show_logo"] else None
    margin = 20 * mm
    size = max(9, min(14, int(k["font_size"] or 11)))

    _pattern(c, 0, 14 * mm, W, H - 22 * mm, brand)
    c.setFillColor(brand)
    c.rect(0, H - 8 * mm, W, 8 * mm, stroke=0, fill=1)
    tx = margin
    if logo:
        _fit_image(c, logo, margin, H - 38 * mm, 22 * mm, 22 * mm)
        tx = margin + 26 * mm
    c.setFillColor(black)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(tx, H - 25 * mm, (k["title_text"] or doc.ministry.name)[:60])
    c.setFont("Helvetica", 9)
    c.setFillColor(HexColor("#555555"))
    c.drawString(tx, H - 31 * mm, k["letter_subtitle"][:80])
    c.setStrokeColor(brand)
    c.setLineWidth(1)
    c.line(margin, H - 42 * mm, W - margin, H - 42 * mm)

    c.setFillColor(black)
    c.setFont("Helvetica", 9)
    c.drawRightString(W - margin, H - 50 * mm, f"Ref: {_ref(doc)}    Date: {_fmt(doc.issued_at)}")
    c.setFont("Helvetica-Bold", 14)
    c.drawCentredString(W / 2, H - 66 * mm, (k["subtitle_text"] or doc.doc_type.name).upper())

    photo = _image(doc.photo, getattr(doc, "_preview_photo", None)) if k["show_photo"] else None
    body_width = W - 2 * margin - (36 * mm if photo else 0)
    y = H - 82 * mm
    for para in _letter_body(doc).split("\n"):
        y = _wrap(c, para, "Helvetica", size, body_width, margin, y, size * 1.45) - 2 * mm
    if photo:
        _fit_image(c, photo, W - margin - 30 * mm, H - 100 * mm, 30 * mm, 38 * mm)

    # signature block + QR (sides swap with qr_side)
    qr = 32 * mm
    left = k["qr_side"] == "left"
    qx = margin if left else W - margin - qr
    sx = W - margin - 60 * mm if left else margin
    approver = ""
    if doc.approved_by:
        approver = doc.approved_by.get_full_name() or doc.approved_by.get_username()
    c.setStrokeColor(black)
    c.setLineWidth(0.6)
    c.line(sx, 62 * mm, sx + 60 * mm, 62 * mm)
    c.setFillColor(black)
    c.setFont("Helvetica", 10)
    c.drawString(sx, 57 * mm, approver)
    c.setFont("Helvetica", 9)
    c.setFillColor(HexColor("#555555"))
    c.drawString(sx, 52.5 * mm, (k["signature_label"] or doc.ministry.signatory_title or "Authorised signatory")[:50])
    if doc.expires_at:
        c.drawString(sx, 47 * mm, f"Valid until {_fmt(doc.expires_at)}")
    c.drawString(sx, 42 * mm, f"Security code {check_code(doc)}")

    draw_qr(c, url, qx, 38 * mm, qr)
    c.setFillColor(black)
    c.setFont("Helvetica-Bold", 8)
    c.drawCentredString(qx + qr / 2, 33 * mm, _short(doc))
    c.setFont("Helvetica", 6.5)
    c.setFillColor(HexColor("#555555"))
    c.drawCentredString(qx + qr / 2, 29.5 * mm, "Scan to verify, or type this code")

    c.setFillColor(brand)
    c.rect(0, 0, W, 14 * mm, stroke=0, fill=1)
    c.setFillColor(white)
    c.setFont("Helvetica", 7.5)
    footer = k["footer_text"] or (f"Genuine only if the verification page at {urlparse(url).netloc} shows VALID "
                                  "with matching details.")
    c.drawCentredString(W / 2, 7.5 * mm, footer[:140])
    _microprint(c, margin, 3 * mm, W - 2 * margin, f"{doc.ministry.slug.upper()} {_ref(doc)}", white)



# ---------- framed certificate (A4 landscape): birth, marriage, death certificates, etc. ----------
CERT_SIZE = (297 * mm, 210 * mm)
NAVY = HexColor("#16327a")
BLUE = HexColor("#1f5fbf")


def _arc_text(c, text, cx, cy, r, center_deg, font, size, top=True, spacing=0.0):
    """Draw text along a circle. top=True reads clockwise over the top; top=False reads along the bottom."""
    c.setFont(font, size)
    widths = [stringWidth(ch, font, size) for ch in text]
    total = sum(widths) + spacing * (len(text) - 1)
    span = total / r
    if top:
        a = math.radians(center_deg) + span / 2
        for ch, w in zip(text, widths):
            mid = a - (w / 2) / r
            c.saveState()
            c.translate(cx + r * math.cos(mid), cy + r * math.sin(mid))
            c.rotate(math.degrees(mid) - 90)
            c.drawCentredString(0, 0, ch)
            c.restoreState()
            a -= (w + spacing) / r
    else:
        a = math.radians(center_deg) - span / 2
        rr = r + size * 0.72
        for ch, w in zip(text, widths):
            mid = a + (w / 2) / r
            c.saveState()
            c.translate(cx + rr * math.cos(mid), cy + rr * math.sin(mid))
            c.rotate(math.degrees(mid) + 90)
            c.drawCentredString(0, 0, ch)
            c.restoreState()
            a += (w + spacing) / r


def _star(c, cx, cy, r_out, fill=1):
    p = c.beginPath()
    for i in range(10):
        ang = math.radians(90 + i * 36)
        rad = r_out if i % 2 == 0 else r_out * 0.4
        x, y = cx + rad * math.cos(ang), cy + rad * math.sin(ang)
        p.moveTo(x, y) if i == 0 else p.lineTo(x, y)
    p.close()
    c.drawPath(p, stroke=0, fill=fill)


def _stamp(c, cx, cy, R, top_text, bottom_text, color=HexColor("#1b4db0")):
    """Round blue official stamp drawn with vector text."""
    c.saveState()
    c.setStrokeColor(color)
    c.setFillColor(color)
    c.setStrokeAlpha(0.85)
    c.setFillAlpha(0.85)
    c.setLineWidth(1.3)
    c.circle(cx, cy, R, stroke=1, fill=0)
    c.setLineWidth(0.5)
    c.circle(cx, cy, R - 1.6 * mm, stroke=1, fill=0)
    c.circle(cx, cy, R - 8.6 * mm, stroke=1, fill=0)
    rt = R - 5.4 * mm

    def fit(text, max_deg, base=6.2):
        # shrink the type so the text never reaches the side stars
        width = sum(stringWidth(ch, "Helvetica-Bold", base) for ch in text) + 0.5 * (len(text) - 1)
        return min(base, base * math.radians(max_deg) * rt / max(width, 1))

    top_text, bottom_text = top_text[:60], bottom_text[:46]
    st, sb = fit(top_text, 150), fit(bottom_text, 130)
    _arc_text(c, top_text, cx, cy, rt, 90, "Helvetica-Bold", st, top=True, spacing=0.5)
    _arc_text(c, bottom_text, cx, cy, rt - sb * 0.72, 270, "Helvetica-Bold", sb, top=False, spacing=0.5)
    _star(c, cx - (R - 5.0 * mm), cy, 1.5 * mm)
    _star(c, cx + (R - 5.0 * mm), cy, 1.5 * mm)
    _star(c, cx, cy + 1.2 * mm, 5.5 * mm)
    c.restoreState()


def _rosette(c, cx, cy, R, color, alpha=0.12):
    c.saveState()
    c.setStrokeColor(color)
    c.setStrokeAlpha(alpha)
    c.setLineWidth(0.3)
    for k in range(9):
        rad = R * (0.35 + 0.65 * k / 8)
        p = c.beginPath()
        for i in range(0, 361, 3):
            t = math.radians(i)
            rr = rad * (1 + 0.07 * math.sin(14 * t + k * 0.5))
            x, y = cx + rr * math.cos(t), cy + rr * math.sin(t)
            p.moveTo(x, y) if i == 0 else p.lineTo(x, y)
        p.close()
        c.drawPath(p, stroke=1, fill=0)
    c.restoreState()


def _fit_text(c, text, font, size, max_w, min_size=8):
    while size > min_size and stringWidth(text, font, size) > max_w:
        size -= 0.5
    c.setFont(font, size)
    return text


def _cert_date(value):
    try:
        y, m, d = str(value)[:10].split("-")
        return f"{d}/{m}/{y}"
    except ValueError:
        return str(value)


def _certificate(c, doc, k):
    W, H = CERT_SIZE
    brand = _color(doc.ministry, k)
    url = verify_url(doc)
    logo = _image(doc.ministry.logo) if k["show_logo"] else None
    pale = HexColor("#eef4fc")

    # background, guilloche waves and rosette
    c.setFillColor(pale)
    c.rect(0, 0, W, H, stroke=0, fill=1)
    _pattern(c, 0, 8 * mm, W, H - 16 * mm, BLUE)
    _rosette(c, W - 40 * mm, H * 0.40, 30 * mm, BLUE)
    _rosette(c, 40 * mm, H * 0.40, 22 * mm, BLUE, 0.08)
    if k["cert_show_watermark"] and k["show_logo"]:
        wm = _faded(doc.ministry.logo)
        if wm:
            _fit_image(c, wm, W / 2 - 55 * mm, 45 * mm, 110 * mm, 110 * mm)

    # decorative blue border
    band = 7 * mm
    c.setFillColor(BLUE)
    c.rect(0, 0, W, H, stroke=0, fill=1)
    c.setFillColor(pale)
    c.rect(band, band, W - 2 * band, H - 2 * band, stroke=0, fill=1)
    c.saveState()
    c.setStrokeColor(white)
    c.setStrokeAlpha(0.55)
    c.setLineWidth(0.35)
    for k2 in range(3):
        for edge in (0, 1):
            y0 = (band / 2 - 1.2 * mm + k2 * 1.2 * mm) if edge == 0 else (H - band / 2 - 1.2 * mm + k2 * 1.2 * mm)
            p = c.beginPath()
            for x in range(0, int(W) + 1, 3):
                yy = y0 + 0.9 * mm * math.sin(x / 5.0 + k2)
                p.moveTo(x, yy) if x == 0 else p.lineTo(x, yy)
            c.drawPath(p, stroke=1, fill=0)
        for edge in (0, 1):
            x0 = (band / 2 - 1.2 * mm + k2 * 1.2 * mm) if edge == 0 else (W - band / 2 - 1.2 * mm + k2 * 1.2 * mm)
            p = c.beginPath()
            for y in range(0, int(H) + 1, 3):
                xx = x0 + 0.9 * mm * math.sin(y / 5.0 + k2)
                p.moveTo(xx, y) if y == 0 else p.lineTo(xx, y)
            c.drawPath(p, stroke=1, fill=0)
    c.restoreState()
    c.setStrokeColor(BLUE)
    c.setLineWidth(0.8)
    c.rect(band + 1.5 * mm, band + 1.5 * mm, W - 2 * band - 3 * mm, H - 2 * band - 3 * mm, stroke=1, fill=0)

    # header: Somali left, emblem centre, English right
    def head_block(cx, head, sub, head_font="Helvetica-Bold", sub_font="Helvetica-BoldOblique"):
        y = H - 22 * mm
        c.setFillColor(NAVY)
        for line in head.split("\n"):
            c.setFont(head_font, 15)
            c.drawCentredString(cx, y, line)
            y -= 6.4 * mm
        c.setFillColor(HexColor("#1d4fb3"))
        for line in sub.split("\n"):
            if line.strip():
                c.setFont(sub_font, 12)
                c.drawCentredString(cx, y, line)
                y -= 5.6 * mm

    head_block(W * 0.235, k["cert_head_so"], k["cert_sub_so"])
    head_block(W * 0.765, k["cert_head_en"], k["cert_sub_en"] or doc.ministry.name)
    if logo:
        _fit_image(c, logo, W / 2 - 19 * mm, H - 50 * mm, 38 * mm, 38 * mm)
    c.setStrokeColor(BLUE)
    c.setLineWidth(0.6)
    c.line(18 * mm, H - 53 * mm, W - 18 * mm, H - 53 * mm)

    # title banner
    bw, bh = 175 * mm, 21 * mm
    bx, by = (W - bw) / 2, H - 79 * mm
    c.setFillColor(HexColor("#123f8f"))
    c.roundRect(bx, by, bw, bh, 5 * mm, stroke=0, fill=1)
    c.setFillColor(white)
    c.setFont("Helvetica-Bold", 25)
    c.drawCentredString(W / 2, by + 10.8 * mm, k["cert_title_so"])
    spaced = k["cert_title_en"]
    t = c.beginText()
    t.setFont("Helvetica-Bold", 12)
    t.setCharSpace(3)
    t.setTextOrigin(W / 2 - (stringWidth(spaced, "Helvetica-Bold", 12) + 3 * len(spaced)) / 2, by + 3.6 * mm)
    t.textOut(spaced)
    c.saveState()
    c.drawText(t)
    c.restoreState()  # keeps the letter-spacing from leaking into later text

    # details panel
    rows = [(k["cert_name_label"], doc.holder_name)]
    data = doc.data or {}
    for key, spec in doc.doc_type.field_items():
        if key in data:
            label = spec.get("label") if isinstance(spec, dict) else None
            kind = spec.get("type", "text") if isinstance(spec, dict) else spec
            value = _cert_date(data[key]) if kind == "date" else data[key]
            rows.append((label or key.replace("_", " ").title(), str(value)))
    if doc.serial_number:
        rows.append((k["cert_number_label"], doc.serial_number))
    px, pw = 20 * mm, W - 40 * mm
    ptop, pbot = by - 4 * mm, 61 * mm
    c.setFillColor(white)
    c.setFillAlpha(0.55)
    c.roundRect(px, pbot, pw, ptop - pbot, 4 * mm, stroke=0, fill=1)
    c.setFillAlpha(1)
    c.setStrokeColor(BLUE)
    c.setLineWidth(0.5)
    c.roundRect(px, pbot, pw, ptop - pbot, 4 * mm, stroke=1, fill=0)
    pitch = max(6.8 * mm, min(10 * mm, (ptop - pbot - 6 * mm) / max(len(rows), 1)))
    y = ptop - 3 * mm - pitch * 0.72
    for label, value in rows[:9]:
        c.setFillColor(NAVY)
        c.setFont("Times-Bold", 14.5)
        c.drawString(px + 10 * mm, y, label)
        c.setFillColor(black)
        c.drawString(px + 78 * mm, y, ":")
        c.setFillColor(HexColor("#111111"))
        _fit_text(c, value, "Times-Bold", 16, pw - 96 * mm)
        c.drawString(px + 90 * mm, y, value)
        y -= pitch

    # bottom row: QR + codes (left), stamp (centre), signature (right)
    qr = 34 * mm
    draw_qr(c, url, 20 * mm, 22 * mm, qr)
    c.setFillColor(black)
    c.setFont("Helvetica-Bold", 7.5)
    c.drawCentredString(20 * mm + qr / 2, 17.8 * mm, _short(doc))
    c.setFont("Helvetica", 6)
    c.setFillColor(HexColor("#445"))
    c.drawCentredString(20 * mm + qr / 2, 14.3 * mm, f"Security code {check_code(doc)}")

    if k["cert_show_stamp"]:
        stamp_img = _image(doc.ministry.stamp_image) if getattr(doc.ministry, "stamp_image", None) else None
        if stamp_img:
            _fit_image(c, stamp_img, W / 2 - 21 * mm, 17 * mm, 42 * mm, 42 * mm)
        else:
            _stamp(c, W / 2, 38 * mm, 21 * mm, k["cert_stamp_top"], k["cert_stamp_bottom"] or doc.ministry.name.upper())

    sx0, sx1 = W - 98 * mm, W - 20 * mm
    sig = _image(doc.ministry.signature_image) if getattr(doc.ministry, "signature_image", None) else None
    if sig:
        _fit_image(c, sig, sx0 + 8 * mm, 36 * mm, 60 * mm, 20 * mm)
    c.setStrokeColor(black)
    c.setLineWidth(0.6)
    c.line(sx0, 35.5 * mm, sx1, 35.5 * mm)
    cx = (sx0 + sx1) / 2
    c.setFillColor(black)
    sig_so = k["cert_sig_so"]
    sig_en = k["cert_sig_en"] or doc.ministry.signatory_title or ""
    yy = 30.5 * mm
    if sig_so:
        c.setFont("Times-Bold", 12.5)
        c.drawCentredString(cx, yy, sig_so)
        yy -= 5 * mm
    if sig_en:
        c.setFont("Times-Italic", 11.5)
        c.drawCentredString(cx, yy, sig_en)
        yy -= 5 * mm
    c.setFont("Helvetica", 7)
    c.setFillColor(HexColor("#445"))
    c.drawCentredString(cx, max(yy, 15 * mm), f"{k['cert_date_label']}: {_fmt(doc.issued_at)}   Ref {_ref(doc)}")

    # footer notice + microprint
    c.setFont("Helvetica", 6.3)
    c.setFillColor(HexColor("#445"))
    footer = k["footer_text"] or (f"Genuine only if the page at {urlparse(url).netloc} shows VALID with the same name "
                                  "and registration number.")
    c.drawCentredString(W / 2, 11 * mm, footer[:150])
    _microprint(c, band + 3 * mm, band + 2 * mm, W - 2 * band - 6 * mm, f"{doc.ministry.slug.upper()} {_ref(doc)}", brand)


# ---------- QR sticker for registered paper documents ----------
def _label(c, doc, k):
    W, H = LABEL_SIZE
    brand = _color(doc.ministry, k)
    url = verify_url(doc)
    c.setStrokeColor(brand)
    c.setLineWidth(0.6)
    c.roundRect(0.6 * mm, 0.6 * mm, W - 1.2 * mm, H - 1.2 * mm, 2 * mm, stroke=1, fill=0)
    qr = 24 * mm
    draw_qr(c, url, 3 * mm, (H - qr) / 2 + 2 * mm, qr)
    c.setFillColor(black)
    c.setFont("Helvetica-Bold", 5.6)
    c.drawCentredString(3 * mm + qr / 2, 4.2 * mm, _short(doc))
    tx = 31 * mm
    y = H - 7 * mm
    c.setFillColor(brand)
    y = _wrap(c, doc.ministry.name, "Helvetica-Bold", 6.6, W - tx - 3 * mm, tx, y, 7.6)
    c.setFillColor(black)
    y = _wrap(c, doc.doc_type.name, "Helvetica", 6, W - tx - 3 * mm, tx, y - 0.5 * mm, 7)
    c.setFillColor(HexColor("#555555"))
    c.setFont("Helvetica", 5)
    c.drawString(tx, y - 1.5 * mm, f"Registered paper  Ref {_ref(doc)}")
    c.drawString(tx, y - 5 * mm, f"Security code {check_code(doc)}")
    c.setFont("Helvetica", 4.6)
    c.drawString(tx, 4.2 * mm, urlparse(url).netloc[:34])
    c.drawString(tx, 2.2 * mm, "Scan to verify this document")


def build_label_sheet_pdf(docs) -> bytes:
    """A4 sheets of 3 x 7 stickers (63.5 x 38.1 mm). Print at 100%."""
    lw, lh = LABEL_SIZE
    cols, rows = 3, 7
    gx = 2.54 * mm
    left = (A4[0] - (cols * lw + (cols - 1) * gx)) / 2
    top = A4[1] - 15.1 * mm
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4, invariant=1)
    per = cols * rows
    for start in range(0, len(docs), per):
        for j, d in enumerate(docs[start:start + per]):
            col, row = j % cols, j // cols
            c.saveState()
            c.translate(left + col * (lw + gx), top - (row + 1) * lh)
            _label(c, d, cfg(d.doc_type))
            c.restoreState()
        c.showPage()
    c.setTitle("QR sticker sheet")
    c.save()
    return buf.getvalue()


# ---------- public API ----------
def build_pdf(doc, preview=False) -> bytes:
    k = cfg(doc.doc_type)
    buf = io.BytesIO()
    if getattr(doc, "is_legacy", False):
        c = canvas.Canvas(buf, pagesize=LABEL_SIZE, invariant=1)
        _label(c, doc, k)
        if preview:
            _watermark(c, *LABEL_SIZE)
        c.showPage()
    elif doc.doc_type.layout == "certificate":
        c = canvas.Canvas(buf, pagesize=CERT_SIZE, invariant=1)
        _certificate(c, doc, k)
        if preview:
            _watermark(c, *CERT_SIZE)
        c.showPage()
    elif doc.doc_type.layout == "letter":
        c = canvas.Canvas(buf, pagesize=A4, invariant=1)
        _letter(c, doc, k)
        if preview:
            _watermark(c, *A4)
        c.showPage()
    else:
        c = canvas.Canvas(buf, pagesize=CARD_SIZE, invariant=1)
        for side in (_card_front, _card_back):
            side(c, doc, k)
            if preview:
                _watermark(c, *CARD_SIZE)
            c.showPage()
    c.setTitle(f"{doc.doc_type.name} - {doc.holder_name}")
    c.setAuthor(doc.ministry.name)
    c.save()
    return buf.getvalue()


def _crop_marks(c, x, y, w, h):
    c.saveState()
    c.setStrokeColor(HexColor("#999999"))
    c.setLineWidth(0.3)
    m = 2.5 * mm
    for cx, cy, dx, dy in ((x, y, -1, -1), (x + w, y, 1, -1), (x, y + h, -1, 1), (x + w, y + h, 1, 1)):
        c.line(cx, cy, cx + dx * m, cy)
        c.line(cx, cy, cx, cy + dy * m)
    c.restoreState()


def build_sheet_pdf(docs) -> bytes:
    """A4 sheets, 2 x 5 cards. Each sheet is a front page followed by a back page with the columns
    mirrored, so printing double-sided (flip on long edge) lines every back up with its front."""
    cw, ch = CARD_SIZE
    cols, rows = 2, 5
    gx, gy = 8 * mm, 4 * mm
    left = (A4[0] - (cols * cw + (cols - 1) * gx)) / 2
    top = A4[1] - (A4[1] - (rows * ch + (rows - 1) * gy)) / 2
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4, invariant=1)
    per = cols * rows
    for start in range(0, len(docs), per):
        chunk = docs[start:start + per]
        for side, label in ((_card_front, "FRONT"), (_card_back, "BACK (mirrored for double-sided printing)")):
            c.setFont("Helvetica", 6)
            c.setFillColor(HexColor("#888888"))
            c.drawString(10 * mm, 6 * mm, f"Sheet {start // per + 1} - {label} - print at 100% (no scaling)")
            for j, d in enumerate(chunk):
                col, row = j % cols, j // cols
                if side is _card_back:
                    col = cols - 1 - col
                x = left + col * (cw + gx)
                y = top - (row + 1) * ch - row * gy
                _crop_marks(c, x, y, cw, ch)
                c.saveState()
                c.translate(x, y)
                side(c, d, cfg(d.doc_type))
                c.restoreState()
            c.showPage()
    c.setTitle("ID card print sheet")
    c.save()
    return buf.getvalue()


def attach_pdf(doc):
    """Render, store the PDF on the document and record its SHA-256."""
    from .pdfsign import sign_pdf_bytes
    data = sign_pdf_bytes(build_pdf(doc), doc)  # digital signature; falls back to unsigned on any problem
    doc.file_hash = hashlib.sha256(data).hexdigest()
    name = f"{doc.ministry.slug}-{_ref(doc)}.pdf"
    doc.issued_file.save(name, ContentFile(data), save=False)
    doc.save(update_fields=["issued_file", "file_hash"])
    return data
