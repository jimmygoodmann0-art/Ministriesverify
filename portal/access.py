"""Role checks. Rules: admin implies issuer + approver. Superusers see every ministry."""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.db.models import Q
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


def ministry_ids(user, role=None):
    if user.is_superuser:
        return list(Ministry.objects.filter(is_active=True).values_list("id", flat=True))
    return [mid for mid, roles in role_map(user).items()
            if role is None or "admin" in roles or role in roles]


def visible_documents(user):
    from ministries.groups import ALL, LOCAL, current_section, local_slugs
    qs = Document.objects.filter(ministry_id__in=ministry_ids(user))
    section = current_section.get()
    if section != ALL:  # the "Local Government" / "Ministries" switch at the top of the portal
        local = Q(ministry__slug__in=local_slugs())
        qs = qs.filter(local) if section == LOCAL else qs.exclude(local)
    return (qs
            .select_related("ministry", "doc_type", "created_by", "approved_by"))


def staff_required(view):
    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        if not ministry_ids(request.user):
            raise PermissionDenied("Your account is not assigned to any ministry yet.")
        return view(request, *args, **kwargs)
    return wrapper
