from .access import ministry_ids
from .middleware import required_for
from .models import TotpDevice


def nav(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated or not request.path.startswith("/portal/"):
        return {}
    # Hide all navigation until the two-factor step is finished (same rule as TwoFactorMiddleware).
    if request.session.get("otp_user_id") != user.pk and (
            TotpDevice.objects.filter(user=user, confirmed=True).exists() or required_for(user)):
        return {"locked": True}
    return {"is_ministry_admin": bool(ministry_ids(user, "admin"))}
