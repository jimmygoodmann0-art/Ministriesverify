from django.urls import path
from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("find", views.lookup, name="find"),
    path("v/<str:token>", views.verify, name="verify"),
    path("v/<str:token>/report", views.report, name="report"),
    path("check-file", views.check_file, name="check_file"),
    path("apply/", views.apply_home, name="apply_home"),
    path("apply/<int:type_id>/", views.apply_form, name="apply_form"),
    path("stats/", views.stats, name="stats"),
    path("report-status/", views.report_status, name="report_status"),
    path("track/", views.track, name="track"),
    path("scan/", views.scanner, name="scanner"),
    path("scan/offline-list", views.scan_offline_list, name="scan_offline_list"),
    path("scan/check", views.scan_check, name="scan_check"),
    path("manifest.webmanifest", views.manifest),
    path("sw.js", views.service_worker),
    path("signing-cert.pem", views.signing_certificate),
]
