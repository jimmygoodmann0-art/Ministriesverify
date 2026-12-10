import hashlib

from django.apps import AppConfig
from django.contrib.auth.signals import user_logged_in, user_login_failed


def _forget_otp(sender, request, user, **kwargs):
    if request is not None:
        request.session.pop("otp_user_id", None)  # every new sign-in must pass the second factor again


def _record_login(sender, request, user, **kwargs):
    """Log every sign-in; flag the first time an account is used from a browser/device it has not used before."""
    if request is None:
        return
    try:
        import time
        request.session["login_at"] = int(time.time())
    except Exception:
        pass
    try:
        from .models import AuditLog
        agent = request.META.get("HTTP_USER_AGENT", "")[:200]
        dev = hashlib.sha256(agent.encode()).hexdigest()[:12]
        earlier = AuditLog.objects.filter(user=user, action__in=("login", "login_new_device"))
        known = earlier.filter(detail__startswith=f"dev:{dev}").exists()
        action = "login" if known or not earlier.exists() else "login_new_device"
        AuditLog.objects.create(user=user, action=action, detail=f"dev:{dev} {agent}"[:300],
                                ip=request.META.get("REMOTE_ADDR") or None)
    except Exception:  # logging must never block a sign-in
        pass


def _record_failed(sender, credentials, request=None, **kwargs):
    try:
        from .models import AuditLog
        ip = request.META.get("REMOTE_ADDR") if request is not None else None
        AuditLog.objects.create(user=None, action="login_failed",
                                detail=str((credentials or {}).get("username", ""))[:100], ip=ip or None)
    except Exception:
        pass


class PortalConfig(AppConfig):
    name = "portal"

    def ready(self):
        user_logged_in.connect(_forget_otp, dispatch_uid="portal_forget_otp")
        user_logged_in.connect(_record_login, dispatch_uid="portal_record_login")
        user_login_failed.connect(_record_failed, dispatch_uid="portal_record_failed")
