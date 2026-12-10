"""PDF generation: ID cards (CR80, 2 sides), A4 letters, and A4 print sheets of cards.

ReportLab only. The QR is drawn as vector so it prints sharp at any size.
PDFs use invariant=1 so identical input gives identical bytes (stable SHA-256).
Look and feel is controlled per document type by DocumentType.layout_config (see DEFAULT_CFG).
"""
import hashlib
import io
import re
from pathlib import Path

from django.core.files.storage import default_storage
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
A4_LANDSCAPE = (297 * mm, 210 * mm)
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
    # style="certificate": landscape A4 bilingual certificate (e.g. birth certificate). Set in layout_config only.
    "style": "",
    "header_left": [],           # lines top-left; blank = defaults in _certificate
    "header_right": [],
    "title_so": "",              # blank = document type name
    "title_en": "",
    "rows": [],                  # [[label, data_key], ...]; key "@name" = holder name; blank = birth-certificate rows
    "stamp_top": "DOWLADDA PUNTLAND EE SOOMAALIYA",
    "stamp_bottom": "PUNTLAND STATE OF SOMALIA",
    "emblem": "",                # asset in documents/assets/ used as header emblem + watermark; blank = ministry logo
    "issue_place": "",           # printed beside the QR with the issue date; blank = hidden
    "cert_photo": False,         # certificate style: print the holder photo (if one was uploaded) in the details panel
    "public_hide": [],           # data keys left off the PUBLIC verification page (the PDF is unchanged)
}

ASSETS = Path(__file__).resolve().parent / "assets"

# Birth-certificate rows (Somali label, data key). "@name" is the holder name.
DEFAULT_CERT_ROWS = [
    ["Magaca Buuxa", "@name"],
    ["Taariikhda Dhalashada", "dob"],
    ["Goobta Dhalashada", "place_of_birth"],
    ["Jinsiga", "sex"],
    ["Magaca Aabbaha", "father_name"],
    ["Magaca Hooyada", "mother_name"],
    ["Diiwaangelinta No.", "registration_no"],
]


def cfg(doc_type):
    c = dict(DEFAULT_CFG)
    c.update(doc_type.layout_config or {})
    return c


# ---------- helpers ----------
def _background(c, k, W, H):
    """Draw the imported artwork over the whole page. False if there is none."""
    name = k.get("background")
    if not name:
        return False
    try:
        with default_storage.open(name, "rb") as f:
            c.drawImage(ImageReader(io.BytesIO(f.read())), 0, 0, W, H)
        return True
    except FileNotFoundError:
        return False

def _color(ministry, k):
    for value in (k.get("accent_color"), ministry.primary_color, "#0b5d3b"):
        try:
            return HexColor(value)
        except Exception:
            continue


def _image(field, override=None):
    """ImageReader from bytes (design preview) or from the file storage; None if missing."""
    try:
        if override:
            return ImageReader(io.BytesIO(override))
        if field and field.name:
            with field.storage.open(field.name, "rb") as f:
                return ImageReader(io.BytesIO(f.read()))
    except Exception:
        pass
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

    art = _background(c, k, W, H)
    if not art:
        _pattern(c, 0, 0, W, H - 13 * mm, brand)

    if art:
        pass  # the artwork supplies the header
    elif k["card_style"] == "line":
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
    wanted = [s.strip() for s in k["front_fields"].split(",") if s.strip()] or list(data)[:4]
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

    art = _background(c, k, W, H)
    if not art:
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

    if not art:
        c.setFillColor(brand)
        c.rect(0, 0, W, 14 * mm, stroke=0, fill=1)
        c.setFillColor(white)
        c.setFont("Helvetica", 7.5)
        footer = k["footer_text"] or (f"Genuine only if the verification page at {urlparse(url).netloc} shows VALID "
                                      "with matching details.")
        c.drawCentredString(W / 2, 7.5 * mm, footer[:140])
        _microprint(c, margin, 3 * mm, W - 2 * margin, f"{doc.ministry.slug.upper()} {_ref(doc)}", white)


# ---------- landscape certificate (birth certificate etc.) ----------
NAVY = HexColor("#12306b")


def _cert_value(doc, key):
    if key == "@name":
        return doc.holder_name
    if key == "@ref":
        return _ref(doc)
    if key in ("@issued", "@expires"):
        d = doc.issued_at if key == "@issued" else doc.expires_at
        return d.strftime("%d/%m/%Y") if d else ""
    s = str((doc.data or {}).get(key, ""))
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", s)
    return f"{m.group(3)}/{m.group(2)}/{m.group(1)}" if m else s


def _fmt_num(dt):
    return dt.strftime("%d/%m/%Y") if dt else ""


def _wave_strip(c, x, y, w, h, vertical=False):
    """Interlaced sine lines inside a border strip (guilloche-style, hard to copy cleanly)."""
    c.saveState()
    c.setStrokeColor(white)
    c.setStrokeAlpha(0.5)
    c.setLineWidth(0.35)
    length = h if vertical else w
    thick = w if vertical else h
    for phase in range(4):
        p = c.beginPath()
        for i in range(0, int(length) + 1, 2):
            off = thick / 2 + thick * 0.32 * math.sin(i / 5.5 + phase * math.pi / 2)
            px, py = (x + off, y + i) if vertical else (x + i, y + off)
            p.moveTo(px, py) if i == 0 else p.lineTo(px, py)
        c.drawPath(p, stroke=1, fill=0)
    c.restoreState()


def _arc_text(c, text, cx, cy, r, font, size, top=True):
    """Text on a circle: reads left to right across the top, or across the bottom."""
    total = sum(stringWidth(ch, font, size) for ch in text) / r
    cum = 0.0
    c.setFont(font, size)
    for ch in text:
        w = stringWidth(ch, font, size)
        mid = (cum + w / 2) / r
        cum += w
        theta = math.pi / 2 + total / 2 - mid if top else 3 * math.pi / 2 - total / 2 + mid
        rot = math.degrees(theta) - 90 if top else math.degrees(theta) + 90
        c.saveState()
        c.translate(cx + r * math.cos(theta), cy + r * math.sin(theta))
        c.rotate(rot)
        c.drawCentredString(0, 0, ch)
        c.restoreState()


def _stamp(c, cx, cy, r, logo, top_text, bottom_text, color, ink=None):
    c.saveState()
    c.setStrokeColor(color)
    c.setFillColor(color)
    c.setStrokeAlpha(0.85)
    c.setFillAlpha(0.85)
    c.setLineWidth(1.3)
    c.circle(cx, cy, r, stroke=1, fill=0)
    c.setLineWidth(0.5)
    c.circle(cx, cy, r - 1.6 * mm, stroke=1, fill=0)
    c.circle(cx, cy, r * 0.62, stroke=1, fill=0)
    ring = r * 0.81
    _arc_text(c, top_text, cx, cy, ring + 0.9 * mm, "Helvetica-Bold", 6.2, top=True)
    _arc_text(c, bottom_text, cx, cy, ring + 0.9 * mm, "Helvetica-Bold", 6.2, top=False)
    c.setFont("Helvetica-Bold", 7)
    c.drawCentredString(cx - ring - 0.1 * mm, cy - 0.8 * mm, "*")
    c.drawCentredString(cx + ring + 0.1 * mm, cy - 0.8 * mm, "*")
    c.restoreState()
    if ink:
        box = r * 1.1
        c.drawImage(ink, cx - box / 2, cy - box / 2, box, box, preserveAspectRatio=True, anchor="c", mask="auto")
    elif logo:
        # show only the emblem inside the Garowe logo's own ring (centre 51.5% / 48.9% from top, radius 30.5% of width)
        inner = r * 0.60
        size = inner / 0.305
        c.saveState()
        p = c.beginPath()
        p.circle(cx, cy, inner)
        c.clipPath(p, stroke=0, fill=0)
        c.drawImage(logo, cx - size * 0.515, cy - size * (1 - 0.489), size, size, mask="auto")
        c.restoreState()


def _certificate(c, doc, k):
    W, H = A4_LANDSCAPE
    brand = _color(doc.ministry, k)
    url = verify_url(doc)
    logo = _image(doc.ministry.logo) if k["show_logo"] else None
    emblem_file = ASSETS / f"{k['emblem']}.png" if k["emblem"] and (ASSETS / f"{k['emblem']}.png").exists() else None
    ink_file = ASSETS / f"{k['emblem']}_stamp.png" if emblem_file and (ASSETS / f"{k['emblem']}_stamp.png").exists() else None
    band = 8 * mm

    # paper tint, faint waves, border
    if not _background(c, k, W, H):
        c.setFillColor(HexColor("#eef4ff"))
        c.rect(0, 0, W, H, stroke=0, fill=1)
        _pattern(c, band, band, W - 2 * band, H - 2 * band, brand)
        c.setFillColor(brand)
        for rect in ((0, 0, W, band), (0, H - band, W, band), (0, 0, band, H), (W - band, 0, band, H)):
            c.rect(*rect, stroke=0, fill=1)
        _wave_strip(c, 0, 0, W, band)
        _wave_strip(c, 0, H - band, W, band)
        _wave_strip(c, 0, 0, band, H, vertical=True)
        _wave_strip(c, W - band, 0, band, H, vertical=True)
        c.setStrokeColor(white)
        c.setLineWidth(0.6)
        c.rect(band, band, W - 2 * band, H - 2 * band, stroke=1, fill=0)

    # header: Somali left, English right, logo centre
    left = k["header_left"] or ["DOWLADDA PUNTLAND", "EE SOOMAALIYA", "Dowladda Hoose ee", "Degmada Garowe"]
    right = k["header_right"] or ["PUNTLAND STATE OF SOMALIA", "Garowe Local Government"]
    if emblem_file:
        c.drawImage(str(emblem_file), W / 2 - 31 * mm, H - 51 * mm, 62 * mm, 34 * mm,
                    preserveAspectRatio=True, anchor="c", mask="auto")
    elif logo:
        _fit_image(c, logo, W / 2 - 17 * mm, H - 50 * mm, 34 * mm, 34 * mm)
    y = H - 24 * mm
    for i, line in enumerate(left):
        bold = i < 2 and len(left) > 2
        c.setFillColor(NAVY if bold else brand)
        c.setFont("Times-Bold" if bold else "Times-BoldItalic", 15 if bold else 11)
        c.drawString(18 * mm, y, line)
        y -= 6.5 * mm if bold else 5.5 * mm
    y = H - 24 * mm
    for i, line in enumerate(right):
        c.setFillColor(NAVY if i == 0 else brand)
        c.setFont("Times-Bold", 15 if i == 0 else 13)
        c.drawRightString(W - 18 * mm, y, line)
        y -= 7 * mm
    c.setStrokeColor(brand)
    c.setLineWidth(0.8)
    c.line(14 * mm, H - 52 * mm, W - 14 * mm, H - 52 * mm)

    # title banner
    bx, bw, bh, by = 62 * mm, W - 124 * mm, 19 * mm, H - 74 * mm
    c.setFillColor(NAVY)
    c.roundRect(bx, by, bw, bh, 5 * mm, stroke=0, fill=1)
    c.setFillColor(white)
    c.setFont("Times-Bold", 22)
    c.drawCentredString(W / 2, by + 10.5 * mm, (k["title_so"] or doc.doc_type.name).upper())
    if k["title_en"]:
        sub, spacing = k["title_en"].upper(), 2.2
        c.saveState()  # character spacing is graphics state: keep it from leaking into later text
        t = c.beginText((W - (stringWidth(sub, "Helvetica-Bold", 10.5) + spacing * len(sub))) / 2 + spacing / 2,
                        by + 3.8 * mm)
        t.setFont("Helvetica-Bold", 10.5)
        t.setCharSpace(spacing)
        t.textOut(sub)
        c.drawText(t)
        c.restoreState()

    # details panel with faint logo behind
    px, pw, ptop, pbot = 18 * mm, W - 36 * mm, H - 78 * mm, 64 * mm
    c.setFillColor(white)
    c.setFillAlpha(0.45)
    c.roundRect(px, pbot, pw, ptop - pbot, 4 * mm, stroke=0, fill=1)
    c.setFillAlpha(1)
    if emblem_file or logo:
        c.saveState()
        c.setFillAlpha(0.13 if emblem_file else 0.10)
        if emblem_file:  # large faint emblem on the right of the panel
            c.drawImage(str(emblem_file), W - 18 * mm - 80 * mm, pbot + 4 * mm, 72 * mm, ptop - pbot - 8 * mm,
                        preserveAspectRatio=True, anchor="c", mask="auto")
        else:
            c.drawImage(logo, W / 2 - 26 * mm, pbot + 3 * mm, 52 * mm, ptop - pbot - 6 * mm,
                        preserveAspectRatio=True, anchor="c", mask="auto")
        c.restoreState()
    c.setStrokeColor(brand)
    c.setLineWidth(0.6)
    c.roundRect(px, pbot, pw, ptop - pbot, 4 * mm, stroke=1, fill=0)
    cert_photo = _image(doc.photo, getattr(doc, "_preview_photo", None)) if k.get("cert_photo") else None
    if cert_photo:
        pw_, ph_ = 30 * mm, 38 * mm
        pxp, pyp = px + pw - 6 * mm - pw_, ptop - 5 * mm - ph_
        c.setFillColor(white)
        c.rect(pxp - 1 * mm, pyp - 1 * mm, pw_ + 2 * mm, ph_ + 2 * mm, stroke=0, fill=1)
        _fit_image(c, cert_photo, pxp, pyp, pw_, ph_)
        c.setStrokeColor(brand)
        c.setLineWidth(0.8)
        c.rect(pxp, pyp, pw_, ph_, stroke=1, fill=0)
    rows = k["rows"] or DEFAULT_CERT_ROWS
    step = (ptop - pbot - 6 * mm) / max(len(rows), 1)
    y = ptop - 3 * mm - step * 0.68
    for label, key in rows:
        c.setFillColor(NAVY)
        c.setFont("Times-Bold", 13)
        c.drawString(px + 8 * mm, y, label)
        c.drawString(px + 78 * mm, y, ":")
        c.setFillColor(black)
        c.setFont("Times-Bold", 14.5)
        c.drawString(px + 88 * mm, y, _cert_value(doc, key)[:(38 if cert_photo else 48)])
        y -= step

    # bottom: QR left, stamp centre, signature right
    qr, qx = 31 * mm, 17 * mm
    draw_qr(c, url, qx, 25 * mm, qr)
    c.setFillColor(black)
    c.setFont("Helvetica-Bold", 8)
    c.drawCentredString(qx + qr / 2, 20.5 * mm, _short(doc))
    c.setFont("Helvetica", 6)
    c.setFillColor(HexColor("#44506b"))
    c.drawCentredString(qx + qr / 2, 17.5 * mm, "Scan to verify, or type this code")

    if k["issue_place"]:  # divider, place and issue date beside the QR
        c.setStrokeColor(brand)
        c.setLineWidth(0.6)
        c.line(54 * mm, 22 * mm, 54 * mm, 56 * mm)
        c.setFillColor(NAVY)
        c.setFont("Times-BoldItalic", 13)
        c.drawString(59 * mm, 46 * mm, k["issue_place"][:30])
        c.setFont("Times-BoldItalic", 9)
        c.drawString(59 * mm, 39.5 * mm, "Taariikhda La Soo Saaray:")
        c.setFont("Times-Bold", 15)
        c.drawString(59 * mm, 33 * mm, _fmt_num(doc.issued_at))

    _stamp(c, W / 2 + 6 * mm, 38 * mm, 24 * mm, logo, k["stamp_top"], k["stamp_bottom"], brand, ink=str(ink_file) if ink_file else None)

    sx, sw = W - 18 * mm - 76 * mm, 76 * mm
    approver = ""
    if doc.approved_by:
        approver = doc.approved_by.get_full_name() or doc.approved_by.get_username()
    c.setFillColor(NAVY)
    c.setFont("Times-Italic", 14)
    c.drawCentredString(sx + sw / 2, 46 * mm, approver[:40])
    c.setStrokeColor(black)
    c.setLineWidth(0.6)
    c.line(sx, 43 * mm, sx + sw, 43 * mm)
    parts = [p.strip() for p in re.split(r"\s*/\s*|\n", k["signature_label"] or doc.ministry.signatory_title or "") if p.strip()]
    c.setFillColor(black)
    c.setFont("Times-Bold", 11)
    c.drawCentredString(sx + sw / 2, 38 * mm, (parts[0] if parts else "Authorised signatory")[:50])
    if len(parts) > 1:
        c.setFont("Times-Italic", 10.5)
        c.drawCentredString(sx + sw / 2, 33.5 * mm, parts[1][:50])
    c.setFont("Helvetica", 7)
    c.setFillColor(HexColor("#44506b"))
    c.drawCentredString(sx + sw / 2, 27 * mm, f"Ref {_ref(doc)}   Security code {check_code(doc)}")
    copy_no = str((doc.data or {}).get("copy_no") or "").strip()
    if copy_no:  # lost-certificate reissue: clearly marked, and the earlier copy is no longer valid
        c.setFillColor(HexColor("#9b1c1c"))
        c.setFont("Helvetica-Bold", 8.5)
        c.drawString(59 * mm, 26 * mm, f"DUPLICATE COPY No. {copy_no[:3]}  |  NUSKHAD LABAAD")

    footer = k["footer_text"] or (f"Genuine only if the verification page at {urlparse(url).netloc} shows VALID "
                                  "with matching details.")
    c.setFont("Helvetica", 6.5)
    c.drawCentredString(W / 2, 12.5 * mm, footer[:150])
    _microprint(c, 14 * mm, band + 1.2 * mm, W - 28 * mm, f"{doc.ministry.slug.upper()} {_ref(doc)}", brand)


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
    elif doc.doc_type.layout == "letter" and k.get("style") == "certificate":
        c = canvas.Canvas(buf, pagesize=A4_LANDSCAPE, invariant=1)
        _certificate(c, doc, k)
        if preview:
            _watermark(c, *A4_LANDSCAPE)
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


def build_print_pdf(docs, size="a4"):
    """Several certificate-style documents in one PDF for printing (A4, or A5 scaled down). Unsigned print copy:
    the QR still verifies against the live record."""
    big = A4_LANDSCAPE
    small = (210 * mm, 148.5 * mm)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=small if size == "a5" else big, invariant=1)
    for doc in docs:
        k = cfg(doc.doc_type)
        if size == "a5":
            c.scale(small[0] / big[0], small[1] / big[1])
        _certificate(c, doc, k)
        c.showPage()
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
