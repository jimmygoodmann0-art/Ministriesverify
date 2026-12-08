"""Digital signature on issued PDFs (PAdES via pyHanko).

Adobe Reader then shows who signed and warns if the file was changed after issue.
Identity: set PDF_SIGN_P12_BASE64 (+ PDF_SIGN_P12_PASSWORD) with the government's real certificate to get a
trusted signature. Without it a self-signed certificate is created once and kept encrypted in the database:
tampering is still detected, but readers will say the signer's identity is unverified until the
certificate (downloadable at /signing-cert.pem) is installed as trusted.
Signing never blocks issuing: on any failure the unsigned PDF is used and the error is logged.
"""
import base64
import hashlib
import io
import json
import logging
import os
import secrets
import tempfile
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

log = logging.getLogger(__name__)


def make_self_signed(org="Puntland Document Verification", cn="Document Issuing Authority (self-signed)"):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([
        x509.NameAttribute(NameOID.COUNTRY_NAME, "SO"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, org),
        x509.NameAttribute(NameOID.COMMON_NAME, cn),
    ])
    now = timezone.now()
    cert = (x509.CertificateBuilder()
            .subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=True, key_encipherment=False,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                         crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
            .sign(key, hashes.SHA256()))
    password = secrets.token_urlsafe(24)
    p12 = pkcs12.serialize_key_and_certificates(
        b"issuer", key, cert, None, serialization.BestAvailableEncryption(password.encode()))
    return p12, password, cert.public_bytes(serialization.Encoding.PEM)


def _fernet():
    from cryptography.fernet import Fernet
    key = base64.urlsafe_b64encode(hashlib.sha256((settings.SECRET_KEY + "|pdf-signing").encode()).digest())
    return Fernet(key)


def get_identity():
    """(pkcs12 bytes, password). Real certificate from the environment, else the stored self-signed one."""
    env = os.environ.get("PDF_SIGN_P12_BASE64")
    if env:
        return base64.b64decode(env), os.environ.get("PDF_SIGN_P12_PASSWORD", "")
    from .models import SigningIdentity
    ident = SigningIdentity.objects.filter(name="default").first()
    if ident:
        try:
            blob = json.loads(_fernet().decrypt(bytes(ident.encrypted)))
            return base64.b64decode(blob["p12"]), blob["password"]
        except Exception:
            log.warning("Stored signing identity cannot be decrypted (SECRET_KEY changed?). Creating a new one.")
    p12, password, pem = make_self_signed()
    blob = _fernet().encrypt(json.dumps({"p12": base64.b64encode(p12).decode(), "password": password}).encode())
    SigningIdentity.objects.update_or_create(
        name="default", defaults={"encrypted": blob, "certificate_pem": pem.decode()})
    return p12, password


def public_certificate_pem() -> str:
    """The public certificate only (never the key)."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.serialization import pkcs12
    p12, password = get_identity()
    _, cert, _ = pkcs12.load_key_and_certificates(p12, password.encode() if password else None)
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def sign_pdf_bytes(pdf: bytes, doc) -> bytes:
    if os.environ.get("PDF_SIGNING", "1") != "1":
        return pdf
    path = None
    try:
        from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
        from pyhanko.sign import signers

        p12, password = get_identity()
        with tempfile.NamedTemporaryFile(suffix=".p12", delete=False) as f:
            f.write(p12)
            path = f.name
        signer = signers.SimpleSigner.load_pkcs12(pfx_file=path, passphrase=password.encode() if password else None)
        meta = signers.PdfSignatureMetadata(
            field_name="IssuerSignature", reason=f"Issued by {doc.ministry.name}", location="Puntland")
        out = signers.sign_pdf(IncrementalPdfFileWriter(io.BytesIO(pdf)), meta, signer=signer)
        out.seek(0)
        return out.read()
    except Exception:
        log.exception("PDF signing failed; the unsigned PDF is used instead")
        return pdf
    finally:
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass
