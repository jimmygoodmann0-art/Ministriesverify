"""Signed verification tokens: <public_id hex>.<HMAC signature>.

The server checks the signature BEFORE touching the database, so guessed
or forged codes never reach a lookup.
"""
import base64
import hashlib
import hmac
import uuid

from django.conf import settings


def _sig(public_id_hex: str) -> str:
    mac = hmac.new(
        settings.VERIFY_SIGNING_KEY.encode(), public_id_hex.encode(), hashlib.sha256
    ).digest()[:16]  # 128 bits is plenty and keeps the QR small
    return base64.urlsafe_b64encode(mac).rstrip(b"=").decode()


def make_token(public_id: uuid.UUID) -> str:
    h = public_id.hex
    return f"{h}.{_sig(h)}"


def parse_token(token: str):
    """Return the UUID if the signature is valid, else None."""
    try:
        h, sig = token.split(".", 1)
        public_id = uuid.UUID(hex=h)
    except (ValueError, AttributeError):
        return None
    if not hmac.compare_digest(sig, _sig(public_id.hex)):
        return None
    return public_id


def verify_url(document) -> str:
    return f"{settings.VERIFY_BASE_URL}/v/{make_token(document.public_id)}"


# ---- human-typable short code and per-document security code ----
import re  # noqa: E402

_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no I, O, 0, 1 (easy to misread)


def _digest(label: str) -> bytes:
    return hmac.new(settings.VERIFY_SIGNING_KEY.encode(), label.encode(), hashlib.sha256).digest()


def _encode(digest: bytes, length: int) -> str:
    n = int.from_bytes(digest[:8], "big")
    out = []
    for _ in range(length):
        out.append(_ALPHABET[n & 31])
        n >>= 5
    return "".join(out)


def short_code_for(public_id) -> str:
    """12 characters (60 bits), printed under the QR as ABCD-EFGH-JKLM for when a QR will not scan."""
    c = _encode(_digest("short:" + public_id.hex), 12)
    return f"{c[:4]}-{c[4:8]}-{c[8:]}"


def normalize_short(text: str):
    s = re.sub(r"[^A-Za-z0-9]", "", text or "").upper()
    return f"{s[:4]}-{s[4:8]}-{s[8:]}" if len(s) == 12 else None


def check_code(doc) -> str:
    """6-character code over the holder's printed details. Printed on the card AND shown on the
    verify page, so a changed name, type or expiry date on a forged card cannot match."""
    exp = doc.expires_at.date().isoformat() if doc.expires_at else "-"
    c = _encode(_digest(f"check:{doc.public_id.hex}|{doc.holder_name}|{doc.doc_type.name}|{exp}"), 6)
    return f"{c[:3]}-{c[3:]}"
