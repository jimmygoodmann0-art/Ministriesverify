"""Look of the portal for each group: Local Government (green, Garowe logo) and Ministries (blue, Puntland arms).

Staff who work in only one group always get that group's look. Staff with both get the look of the selected tab;
on "Everything" the standard look is used.
"""
from ministries.groups import ALL, LOCAL, MINISTRIES, local_slugs

BRANDS = {
    LOCAL: {
        "key": LOCAL, "name": "Garowe Local Government", "logo": "verify/garowe_logo.png",
        "title": "Garowe Local Government - Document Registry & Verification Portal",
        "css": ":root{--brand:#0b5d3b;--hover:#084a2f;--press:#063a25;--nav:#0b4a30;--nav-line:#0b4a30;--accent:#0b5d3b;--util:#05261a}"
               "[data-theme=\"dark\"]{--nav:#0a2a1e;--nav-line:#16402f;--accent:#86efac;--util:#04150e}",
    },
    MINISTRIES: {
        "key": MINISTRIES, "name": "Puntland Ministries", "logo": "verify/puntland_arms.png",
        "title": "Puntland Ministries - Document Registry & Verification Portal",
        "css": ":root{--brand:#1f4fb5;--hover:#173e8f;--press:#112f6d;--nav:#12306b;--nav-line:#12306b;--accent:#1f4fb5;--util:#0a1a3d}"
               "[data-theme=\"dark\"]{--nav:#0c1d44;--nav-line:#1b3166;--accent:#93c5fd;--util:#060f26}",
    },
}


def brand_for(slugs, section):
    """slugs: the organisations the user works in. Returns a BRANDS entry or None (standard look)."""
    has_local = bool(slugs & local_slugs())
    has_min = bool(slugs - local_slugs())
    if has_local and not has_min:
        return BRANDS[LOCAL]
    if has_min and not has_local:
        return BRANDS[MINISTRIES]
    if section in (LOCAL, MINISTRIES):
        return BRANDS[section]
    return None
