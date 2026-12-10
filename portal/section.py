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
        token = current_section.set(section if section in CHOICES else ALL)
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
        from .access import ministry_ids
        slugs = set(Ministry.objects.filter(pk__in=ministry_ids(user)).values_list("slug", flat=True))
        show = bool(slugs & local_slugs()) and bool(slugs - local_slugs())
    return {"section": sec, "section_label": LABELS[sec], "sections": [(c, LABELS[c]) for c in CHOICES],
            "show_sections": show}
