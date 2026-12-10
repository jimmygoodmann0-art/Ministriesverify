from ministries.groups import ALL, LABELS, LOCAL, MINISTRIES, current_section

CHOICES = (ALL, LOCAL, MINISTRIES)


class SectionMiddleware:
    """?section=local|ministries|all (remembered in the session) narrows every portal list to one group."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        choice = request.GET.get("section")
        if choice in CHOICES and request.path.startswith("/portal/"):
            request.session["section"] = choice
        section = request.session.get("section", ALL) if request.path.startswith("/portal/") else ALL
        section = section if section in CHOICES else ALL
        user = getattr(request, "user", None)
        if section != ALL and user is not None and user.is_authenticated:
            from ministries.models import Ministry
            from .access import all_ministry_ids
            from ministries.groups import local_slugs
            slugs = set(Ministry.objects.filter(pk__in=all_ministry_ids(user)).values_list("slug", flat=True))
            has = bool(slugs & local_slugs()) if section == LOCAL else bool(slugs - local_slugs())
            if not has:  # e.g. a ministry-only account that still remembers "Local Government"
                section = ALL
                request.session["section"] = ALL
        token = current_section.set(section)
        try:
            return self.get_response(request)
        finally:
            current_section.reset(token)


def section_context(request):
    from ministries.groups import local_slugs
    sec = request.session.get("section", ALL) if hasattr(request, "session") else ALL
    sec = sec if sec in CHOICES else ALL
    user = getattr(request, "user", None)
    show = False
    if user is not None and user.is_authenticated and request.path.startswith("/portal/"):
        from ministries.models import Ministry
        from .access import all_ministry_ids
        slugs = set(Ministry.objects.filter(pk__in=all_ministry_ids(user)).values_list("slug", flat=True))
        show = bool(slugs & local_slugs()) and bool(slugs - local_slugs())
    brand = None
    if user is not None and user.is_authenticated and request.path.startswith("/portal/"):
        from .branding import brand_for
        brand = brand_for(slugs_user, sec) if (slugs_user := _user_slugs(user)) else None
    return {"section": sec, "section_label": LABELS[sec], "sections": [(c, LABELS[c]) for c in CHOICES],
            "show_sections": show, "brand": brand,
            "idle_minutes": getattr(__import__("django.conf", fromlist=["settings"]).settings, "SESSION_IDLE_MINUTES", 30)}


def _user_slugs(user):
    from ministries.models import Ministry
    from .access import all_ministry_ids
    return set(Ministry.objects.filter(pk__in=all_ministry_ids(user)).values_list("slug", flat=True))
