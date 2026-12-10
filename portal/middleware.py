import time
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.urls import reverse

EXEMPT = ("/portal/login/", "/portal/logout/", "/portal/2fa/", "/admin/logout/", "/healthz", "/static/")


def required_for(user):
    mode = getattr(settings, "REQUIRE_2FA", "superuser")
    return mode == "all" or (mode == "superuser" and user.is_superuser)


class TwoFactorMiddleware:
    """Signed-in staff must pass the authenticator step before using /portal/ or /admin/.
    Anyone who enrolled must always pass it; REQUIRE_2FA decides who must enrol (off | superuser | all)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path
        user = getattr(request, "user", None)
        if (user is not None and user.is_authenticated
                and (path.startswith("/portal/") or path.startswith("/admin/"))
                and not path.startswith(EXEMPT)
                and request.session.get("otp_user_id") != user.pk):
            from .models import TotpDevice
            if TotpDevice.objects.filter(user=user, confirmed=True).exists():
                return redirect(f"{reverse('portal:twofa_verify')}?next={quote(path)}")
            if required_for(user):
                return redirect(reverse("portal:twofa_setup"))
        return self.get_response(request)


class SessionLimitMiddleware:
    """Absolute limit: a signed-in session ends SESSION_MAX_HOURS after sign-in, however busy the person is.
    (The idle limit is SESSION_COOKIE_AGE, renewed on every request.)"""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            started = request.session.get("login_at")
            if started is None:
                request.session["login_at"] = int(time.time())
            elif time.time() - started > settings.SESSION_MAX_HOURS * 3600:
                logout(request)
                return redirect(f"{reverse('portal:login')}?expired=1")
        return self.get_response(request)
