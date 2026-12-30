"""Role checks. Rules: admin implies issuer + approver. Superusers see every ministry."""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

from documents.models import Document
from ministries.models import Ministry, Membership


def role_map(user):
    out = {}
    for m in Membership.objects.filter(user=user, ministry__is_active=True):
        out.setdefault(m.ministry_id, set()).add(m.role)
    return out


def has_role(user, ministry_id, role):
    if user.is_superuser:
        return True
    roles = role_map(user).get(ministry_id, set())
    return "admin" in roles or role in roles


def all_ministry_ids(user, role=None):
    """Every organisation the user may work in, ignoring the Local Government / Ministries switch."""
    if user.is_superuser:
        return list(Ministry.objects.filter(is_active=True).values_list("id", flat=True))
    return [mid for mid, roles in role_map(user).items()
            if role is None or "admin" in roles or role in roles]


def ministry_ids(user, role=None):
    """Organisations the user works in, narrowed to the selected section (Local Government or Ministries).
    Every list, form, statistic and export in the portal uses this, so the two sections never mix."""
    from ministries.groups import ALL, LOCAL, current_section, local_slugs
    ids = all_ministry_ids(user, role)
    section = current_section.get()
    if section == ALL or not ids:
        return ids
    local = set(Ministry.objects.filter(pk__in=ids, slug__in=local_slugs()).values_list("pk", flat=True))
    return [i for i in ids if (i in local) == (section == LOCAL)]


def visible_documents(user):
    return (Document.objects.filter(ministry_id__in=ministry_ids(user))
            .select_related("ministry", "doc_type", "created_by", "approved_by"))


def staff_required(view):
    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        # a super admin must get in even before the first organisation exists: they are the one who creates it
        if not request.user.is_superuser and not all_ministry_ids(request.user):
            raise PermissionDenied("Your account is not assigned to any ministry yet.")
        return view(request, *args, **kwargs)
    return wrapper
