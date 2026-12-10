from django.contrib import admin
import os

from django.urls import include, path, re_path

from .views import healthz, healthz_db, serve_media

urlpatterns = [
    path("healthz", healthz),
    path("healthz/db", healthz_db),
    path(os.environ.get("ADMIN_URL", "admin/").strip("/") + "/", admin.site.urls),
    path("portal/", include("portal.urls")),
    path("api/v1/", include("api.urls")),
    path("", include("verify.urls")),
    # Only holder photos and ministry logos are public (shown on the verify page).
    # Issued PDFs are never served here; they go through the login-protected portal and the API.
    re_path(r"^media/(?P<path>(?:photos|logos)/[^/]+)$", serve_media),
]

admin.site.site_header = "Registry administration"
admin.site.site_title = "Registry administration"
admin.site.index_title = "Advanced settings (super admin)"
