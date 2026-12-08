from django.apps import AppConfig
from django.contrib.auth.signals import user_logged_in


def _forget_otp(sender, request, user, **kwargs):
    if request is not None:
        request.session.pop("otp_user_id", None)  # every new sign-in must pass the second factor again


class PortalConfig(AppConfig):
    name = "portal"

    def ready(self):
        user_logged_in.connect(_forget_otp, dispatch_uid="portal_forget_otp")
