"""Time-based one-time passwords (RFC 6238), standard library only. Works with Google Authenticator,
Microsoft Authenticator, Authy, FreeOTP and similar apps."""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _hotp(secret: str, counter: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    h = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    o = h[-1] & 15
    return f"{(struct.unpack('>I', h[o:o + 4])[0] & 0x7fffffff) % 10**6:06d}"


def check(secret: str, code: str, last_counter: int = 0, window: int = 1, now=None):
    """Return the matched time-step counter, or None. A step already used is rejected (no replay)."""
    code = "".join(ch for ch in (code or "") if ch.isdigit())
    if len(code) != 6:
        return None
    t = int((time.time() if now is None else now) // 30)
    for off in range(-window, window + 1):
        counter = t + off
        if counter > last_counter and hmac.compare_digest(_hotp(secret, counter), code):
            return counter
    return None


def otpauth_uri(secret: str, account: str, issuer: str) -> str:
    return (f"otpauth://totp/{quote(issuer)}:{quote(account)}?secret={secret}"
            f"&issuer={quote(issuer)}&algorithm=SHA1&digits=6&period=30")


def qr_svg(text: str, size: int = 220) -> str:
    from reportlab.graphics import renderSVG
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing
    w = QrCodeWidget(text, barLevel="M")
    x0, y0, x1, y1 = w.getBounds()
    d = Drawing(size, size, transform=[size / (x1 - x0), 0, 0, size / (y1 - y0), 0, 0])
    d.add(w)
    svg = renderSVG.drawToString(d)
    return svg[svg.index("<svg"):]


# ---- one-time recovery codes ----
_BACKUP_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"


def _norm_backup(code: str) -> str:
    return "".join(ch for ch in (code or "").lower() if ch.isalnum())


def _hash_backup(code: str) -> str:
    return hashlib.sha256(_norm_backup(code).encode()).hexdigest()


def new_backup_codes(n: int = 8):
    """Return (plain codes to show once, hashes to store). 10 characters = about 50 bits each."""
    plain = []
    for _ in range(n):
        c = "".join(secrets.choice(_BACKUP_ALPHABET) for _ in range(10))
        plain.append(f"{c[:5]}-{c[5:]}")
    return plain, [_hash_backup(p) for p in plain]


def consume_backup(hashes, code):
    """If `code` is an unused recovery code return the remaining hashes, else None."""
    norm = _norm_backup(code)
    if len(norm) != 10:
        return None
    h = _hash_backup(norm)
    for stored in hashes or []:
        if hmac.compare_digest(stored, h):
            return [x for x in hashes if x != stored]
    return None
