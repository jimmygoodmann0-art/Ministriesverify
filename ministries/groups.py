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


def local_slugs():
    raw = os.environ.get("LOCAL_GOVERNMENT_SLUGS", "garowe-local-government")
    return {s.strip() for s in raw.split(",") if s.strip()}


def group_of(slug):
    return LOCAL if slug in local_slugs() else MINISTRIES


def group_label(slug):
    return LABELS[group_of(slug)]
