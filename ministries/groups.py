"""Two groups of organisations, so the system can be presented as "Local Government" and "Ministries".

No database field is needed: organisations listed in LOCAL_GOVERNMENT_SLUGS (comma separated, default Garowe)
are Local Government; every other organisation is a Ministry. To add a municipality, add its slug on Render.
"""
import os
from contextvars import ContextVar

LOCAL, MINISTRIES, ALL = "local", "ministries", "all"
LABELS = {LOCAL: "Local Government", MINISTRIES: "Ministries", ALL: "Everything"}

# The section the signed-in staff member is looking at (set per request by portal.section.SectionMiddleware).
current_section = ContextVar("current_section", default=ALL)


LOCAL_PREFIX = "lg-"   # organisations created as "Local Government" on the Organisations page get this slug prefix
_cache = {"at": 0.0, "data": set()}


def local_slugs(force=False):
    """Env list plus every organisation whose slug starts with lg-. Looked up at most every 30 seconds."""
    import time
    if not force and time.time() - _cache["at"] < 30:
        return _cache["data"]
    slugs = {s.strip() for s in os.environ.get("LOCAL_GOVERNMENT_SLUGS", "garowe-local-government").split(",") if s.strip()}
    try:
        from .models import Ministry
        slugs |= set(Ministry.objects.filter(slug__startswith=LOCAL_PREFIX).values_list("slug", flat=True))
    except Exception:
        return slugs
    _cache["at"], _cache["data"] = time.time(), slugs
    return slugs


def group_of(slug):
    return LOCAL if slug in local_slugs() else MINISTRIES


def group_label(slug):
    return LABELS[group_of(slug)]
