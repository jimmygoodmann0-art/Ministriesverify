"""The portal's side menu. Each person sees only the pages their role can use.

Every entry: (url name, label, icon path, who, other url names that also highlight it).
who: "all", "issuer", "admin" (organisation admin) or "super" (super admin).
"""
from django.urls import reverse

MENU = [
    ("", [
        ("dashboard", "Dashboard", "M3 3h8v8H3zM13 3h8v5h-8zM13 12h8v9h-8zM3 15h8v6H3z", "all", ()),
    ]),
    ("Daily work", [
        ("doc_list", "Documents", "M6 2h9l5 5v15H6zM14 2v6h6M9 13h8M9 17h8", "all", ("doc_detail", "doc_edit")),
        ("doc_new", "Issue document", "M12 5v14M5 12h14", "issuer", ("doc_new_type", "doc_import")),
        ("applications", "Online applications", "M4 5h16v14H4zM4 8l8 5 8-5", "issuer", ()),
        ("print_queue", "Printing queue", "M6 9V3h12v6M6 18H4v-8h16v8h-2M7 14h10v7H7z", "issuer", ()),
        ("expiring", "Expiring soon", "M12 7v5l3 2M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z", "all", ()),
        ("legacy_new", "Register old paper", "M5 3h14v18l-7-4-7 4z", "issuer", ("legacy_new_type",)),
    ]),
    ("Reports", [
        ("registry", "Registry statistics", "M4 4h16v16H4zM4 10h16M10 4v16", "all", ()),
        ("analytics", "Scan analytics", "M4 20V10M10 20V4M16 20v-7M22 20H2", "all", ()),
        ("reports", "Public reports", "M5 22V3h13l-3 5 3 5H5", "all", ()),
        ("exports", "Exports", "M12 3v12M7 10l5 5 5-5M4 21h16", "admin", ()),
    ]),
    ("Administration", [
        ("alerts", "Alerts", "M6 17V11a6 6 0 0 1 12 0v6l2 2H4zM10 21h4", "admin", ()),
        ("staff", "Staff", "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM2 21c0-8 14-8 14 0M17 4a4 4 0 0 1 0 7M18 15c3 1 4 3 4 6",
         "admin", ("staff_new", "staff_edit")),
        ("organisations", "Organisations", "M3 21h18M5 21V8l7-5 7 5v13M9 21v-6h6v6", "super",
         ("organisation_new", "organisation_edit")),
        ("design_list", "Design", "M4 20l4-1L20 7l-3-3L5 16z", "admin", ("design_edit",)),
        ("paper_register", "Security paper", "M12 3 2 21h20zM12 10v5M12 18v.01", "admin", ()),
        ("security", "Security", "M12 2 4 5v6c0 5 3.4 9.4 8 11 4.6-1.6 8-6 8-11V5z", "admin", ()),
        ("api_access", "Statistics access", "M8 9l-4 3 4 3M16 9l4 3-4 3M14 5l-4 14", "admin", ()),
        ("translations", "Somali review", "M4 5h9M8.5 3v2M6 5c1 4 3 6 6 8M12 5c-1 4-4 7-8 9M14 21l4-10 4 10M15.5 18h5",
         "super", ()),
        ("health", "Health", "M3 12h4l3-8 4 16 3-8h4", "super", ()),
    ]),
    ("Help", [
        ("guide", "Help guide", "M12 17v.01M9.5 9a2.5 2.5 0 1 1 3.5 2.3c-.7.4-1 1-1 1.7M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z",
         "all", ()),
        ("posters", "Public posters", "M5 3h14v18H5zM9 8h6M9 12h6M9 16h3", "all", ()),
    ]),
]
FOLDED = ("Administration", "Help")  # closed until the person opens them or is on one of their pages


def build_menu(current, *, issuer, admin, superuser):
    allowed = {"all"} | ({"issuer"} if issuer or superuser else set()) \
        | ({"admin"} if admin or superuser else set()) | ({"super"} if superuser else set())
    groups = []
    for title, entries in MENU:
        items = [{"name": n, "label": label, "icon": icon, "url": reverse(f"portal:{n}"),
                  "on": current == n or current in also}
                 for n, label, icon, who, also in entries if who in allowed]
        if items:
            groups.append({"title": title, "items": items, "folds": title in FOLDED,
                           "open": any(i["on"] for i in items)})
    return groups


ROLE_ORDER = (("admin", "Ministry admin"), ("approver", "Approver"), ("issuer", "Issuer"))


def account_card(user, current):
    """The signed-in person, for the foot of the side menu and the profile page."""
    from .access import role_map
    name = user.get_full_name().strip() or user.get_username()
    words = [w for w in name.replace("_", " ").replace(".", " ").split() if w]
    if user.is_superuser:
        role = "Super admin"
    else:
        held = set().union(*role_map(user).values())
        role = next((label for key, label in ROLE_ORDER if key in held), "")
    return {"name": name, "initials": "".join(w[0] for w in (words[:1] + words[1:][-1:])).upper() or "?", "role": role,
            "on": {"profile": "profile", "settings": "settings", "password_change": "settings",
                   "twofa_setup": "settings", "twofa_codes": "settings"}.get(current, "")}
