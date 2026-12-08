import io
import uuid

from django.core.files.base import ContentFile
from PIL import Image, ImageOps

MAX_SIDE = 800


def normalize_photo(source) -> ContentFile:
    """Decode, fix orientation, strip metadata, shrink to 800px, re-encode as JPEG (~50-100 KB)."""
    if hasattr(source, "seek"):
        source.seek(0)
    raw = source.read() if hasattr(source, "read") else source
    img = Image.open(io.BytesIO(raw))
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):
        background = Image.new("RGB", img.size, "white")
        rgba = img.convert("RGBA")
        background.paste(rgba, mask=rgba.split()[-1])
        img = background
    else:
        img = img.convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=85, optimize=True)
    return ContentFile(out.getvalue(), name=f"{uuid.uuid4().hex}.jpg")


def placeholder_photo_bytes(seed=0) -> bytes:
    """Neutral silhouette for demos and design previews (no real people)."""
    from PIL import ImageDraw
    palette = ["#cfd8dc", "#d7ccc8", "#c5cae9", "#c8e6c9", "#ffe0b2"]
    img = Image.new("RGB", (300, 380), palette[seed % len(palette)])
    d = ImageDraw.Draw(img)
    d.ellipse((95, 70, 205, 180), fill="#78909c")
    d.ellipse((40, 200, 260, 460), fill="#78909c")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()
