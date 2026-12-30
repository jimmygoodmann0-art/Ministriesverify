from .access import all_ministry_ids, ministry_ids
from .menu import account_card, build_menu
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
    is_admin = bool(ministry_ids(user, "admin"))
    match = getattr(request, "resolver_match", None)
    ctx = {"is_ministry_admin": is_admin, "menu": build_menu(
        match.url_name if match else "", issuer=bool(all_ministry_ids(user, "issuer")), admin=is_admin,
        superuser=user.is_superuser), "me": account_card(user, match.url_name if match else "")}
    if is_admin:
        from django.core.cache import cache
        from ministries.groups import current_section
        key = "alert_count_%s_%s" % ("super" if user.is_superuser else user.pk, current_section.get())
        n = cache.get(key)
        if n is None:
            try:
                from .alerts import compute_alerts
                n = len([a for a in compute_alerts(user) if a["level"] != "info"])
            except Exception:
                n = 0
            cache.set(key, n, 300)
        ctx["alert_count"] = n
    return ctx
