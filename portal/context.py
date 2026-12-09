from .access import ministry_ids


def nav(request):
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated and request.path.startswith("/portal/"):
        return {"is_ministry_admin": bool(ministry_ids(user, "admin"))}
    return {}
