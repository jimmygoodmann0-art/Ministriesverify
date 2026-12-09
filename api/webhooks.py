"""Outgoing webhooks: signed JSON POSTs to a ministry's own system.

Each request carries X-Webhook-Signature: sha256=HMAC(secret, timestamp + "." + body) and
X-Webhook-Timestamp, so the receiver can check it is genuine and fresh. Delivery runs in a background
thread (no extra infrastructure) with up to 3 attempts; every attempt is logged in WebhookDelivery.
Targets that resolve to private or internal addresses are refused (SSRF protection) and redirects are not followed.
"""
import hashlib
import hmac
import ipaddress
import json
import logging
import socket
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

from django.conf import settings
from django.db import close_old_connections, transaction
from django.utils import timezone

log = logging.getLogger(__name__)

EVENTS = ["document.issued", "document.revoked", "document.superseded", "report.created"]
RETRY_DELAYS = (0, 4, 20)  # seconds before attempt 1, 2, 3


def doc_payload(doc):
    from documents.models import Document
    from documents.signing import verify_url
    return {
        "id": str(doc.public_id),
        "status": doc.effective_status,
        "doc_type": doc.doc_type.name,
        "holder_name": doc.holder_name,
        "external_ref": doc.external_ref,
        "registration_number": doc.serial_number,
        "issued_at": doc.issued_at.isoformat() if doc.issued_at else None,
        "expires_at": doc.expires_at.isoformat() if doc.expires_at else None,
        "verify_url": verify_url(doc) if doc.status == Document.Status.ACTIVE else None,
    }


def check_url(url):
    """Return None if the URL is acceptable, else a reason."""
    p = urlparse(url)
    if p.scheme != "https" and not (settings.DEBUG and p.scheme == "http"):
        return "URL must start with https://"
    if not p.hostname:
        return "URL has no host"
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or 443, proto=socket.IPPROTO_TCP)
    except OSError:
        return "Host name does not resolve"
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
                or ip.is_multicast or ip.is_unspecified):
            if not settings.DEBUG:
                return "Host points to a private or internal address"
    return None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _post(url, body, headers):
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with opener.open(req, timeout=8) as resp:
            return resp.status, ""
    except urllib.error.HTTPError as e:
        return e.code, f"HTTP {e.code}"
    except Exception as e:  # network errors, timeouts
        return 0, str(e)[:200]


def deliver(delivery_id):
    from .models import WebhookDelivery
    close_old_connections()
    try:
        d = WebhookDelivery.objects.select_related("webhook").get(pk=delivery_id)
        hook = d.webhook
        body = json.dumps({"event": d.event, "delivery_id": d.pk, "created": d.created_at.isoformat(),
                           "data": d.payload}, separators=(",", ":")).encode()
        for delay in RETRY_DELAYS:
            if delay:
                time.sleep(delay)
            problem = check_url(hook.url)
            if problem:
                code, err = 0, problem
            else:
                ts = str(int(time.time()))
                sig = hmac.new(hook.secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()
                code, err = _post(hook.url, body, {
                    "Content-Type": "application/json", "User-Agent": "PuntlandVerify-Webhook/1",
                    "X-Webhook-Event": d.event, "X-Webhook-Id": str(d.pk),
                    "X-Webhook-Timestamp": ts, "X-Webhook-Signature": f"sha256={sig}"})
            d.attempts += 1
            d.last_status_code = code or None
            d.last_error = err
            if 200 <= code < 300:
                d.status, d.delivered_at, d.last_error = d.Status.OK, timezone.now(), ""
                d.save()
                return
            d.status = d.Status.FAILED if d.attempts >= len(RETRY_DELAYS) else d.Status.PENDING
            d.save()
            if problem:  # no point retrying a refused target
                d.status = d.Status.FAILED
                d.save()
                return
    except Exception:
        log.exception("webhook delivery %s crashed", delivery_id)
    finally:
        close_old_connections()


def _start(ids):
    for i in ids:
        threading.Thread(target=deliver, args=(i,), daemon=True).start()


def emit(event, doc, extra=None):
    """Queue the event for every active webhook of the document's ministry that wants it."""
    from .models import Webhook, WebhookDelivery
    try:
        hooks = [h for h in Webhook.objects.filter(ministry_id=doc.ministry_id, is_active=True)
                 if not h.events or event in h.events]
        if not hooks:
            return
        payload = doc_payload(doc)
        if extra:
            payload.update(extra)
        ids = [WebhookDelivery.objects.create(webhook=h, event=event, payload=payload).pk for h in hooks]
        transaction.on_commit(lambda: _start(ids))
    except Exception:
        log.exception("could not queue webhook %s", event)
