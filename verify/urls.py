from django.urls import path
from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("find", views.lookup, name="find"),
    path("v/<str:token>", views.verify, name="verify"),
    path("v/<str:token>/report", views.report, name="report"),
    path("check-file", views.check_file, name="check_file"),
    path("scan/", views.scanner, name="scanner"),
    path("scan/check", views.scan_check, name="scan_check"),
    path("manifest.webmanifest", views.manifest),
    path("sw.js", views.service_worker),
    path("signing-cert.pem", views.signing_certificate),
]
