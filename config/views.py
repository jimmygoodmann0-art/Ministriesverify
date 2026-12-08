import mimetypes

from django.core.exceptions import SuspiciousOperation
from django.core.files.storage import default_storage
from django.db import connection
from django.http import Http404, HttpResponse


def healthz(request):
    """Cheap liveness check (also fine for an uptime pinger: it does not wake the database)."""
    return HttpResponse("ok")


def healthz_db(request):
    connection.ensure_connection()
    return HttpResponse("ok")


def serve_media(request, path):
    """Public photos and logos only, read through whichever storage is configured."""
    if not path.startswith(("photos/", "logos/")) or ".." in path:
        raise Http404
    ctype = mimetypes.guess_type(path)[0] or ""
    if not ctype.startswith("image/"):
        raise Http404
    try:
        with default_storage.open(path, "rb") as f:
            data = f.read()
    except (OSError, SuspiciousOperation):
        raise Http404
    resp = HttpResponse(data, content_type=ctype)
    resp["Cache-Control"] = "public, max-age=86400"
    resp["X-Content-Type-Options"] = "nosniff"
    return resp
