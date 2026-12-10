from functools import wraps

from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django_ratelimit.decorators import ratelimit

from .models import ApiKey, hash_key


def err(status, code, detail=""):
    return JsonResponse({"error": code, "detail": detail}, status=status)


STATS_PREFIX = "[stats] "   # keys named like this can only read the anonymous statistics endpoint


def api_endpoint(*methods, stats=False):
    """CSRF-exempt, rate limited, method-checked, Bearer-key authenticated."""
    def deco(view):
        @csrf_exempt
        @ratelimit(key="ip", rate="120/m", block=False)
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if getattr(request, "limited", False):
                return err(429, "rate_limited", "Too many requests. Slow down.")
            if request.method not in methods:
                return err(405, "method_not_allowed", f"Use {', '.join(methods)}.")
            header = request.META.get("HTTP_AUTHORIZATION", "")
            if not header.startswith("Bearer "):
                return err(401, "missing_key", "Send header: Authorization: Bearer <api key>")
            key = (ApiKey.objects.select_related("ministry", "service_user")
                   .filter(key_hash=hash_key(header[7:].strip()), is_active=True, ministry__is_active=True)
                   .first())
            if key is None:
                return err(401, "invalid_key", "Unknown or disabled API key.")
            if key.name.startswith(STATS_PREFIX) and not stats:
                return err(403, "statistics_key", "This key can only read /api/v1/statistics/.")
            ApiKey.objects.filter(pk=key.pk).update(last_used_at=timezone.now())
            request.api_key = key
            return view(request, *args, **kwargs)
        return wrapper
    return deco
