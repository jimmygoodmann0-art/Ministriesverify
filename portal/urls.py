from django.contrib.auth.views import LogoutView
from django.contrib.auth import views as auth_views
from django.urls import path
from . import views

app_name = "portal"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("login/", views.PortalLogin.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("2fa/setup/", views.twofa_setup, name="twofa_setup"),
    path("2fa/verify/", views.twofa_verify, name="twofa_verify"),
    path("2fa/disable/", views.twofa_disable, name="twofa_disable"),
    path("2fa/codes/", views.twofa_codes, name="twofa_codes"),
    path("exports/", views.exports, name="exports"),
    path("exports/download/", views.export_download, name="export_download"),
    path("design/", views.design_list, name="design_list"),
    path("design/<int:type_id>/", views.design_edit, name="design_edit"),
    path("design/<int:type_id>/preview/", views.design_preview, name="design_preview"),
    path("health/", views.health, name="health"),
    path("backup/download/", views.backup_download, name="backup_download"),
    path("backup/cron/", views.backup_cron, name="backup_cron"),
    path("analytics/", views.analytics, name="analytics"),
    path("registry/", views.registry, name="registry"),
    path("applications/", views.applications, name="applications"),
    path("applications/<int:pk>/decide/", views.application_decide, name="application_decide"),
    path("expiring/", views.expiring, name="expiring"),
    path("documents/<int:pk>/receipt/", views.doc_receipt, name="doc_receipt"),
    path("alerts/", views.alerts, name="alerts"),
    path("alerts/cron/", views.alerts_cron, name="alerts_cron"),
    path("translations/", views.translations, name="translations"),
    path("staff/", views.staff, name="staff"),
    path("account/password/", auth_views.PasswordChangeView.as_view(
        template_name="portal/password_change.html", success_url="/portal/")
        , name="password_change"),
    path("guide/", views.guide, name="guide"),
    path("security/", views.security, name="security"),
    path("security/audit.csv", views.audit_export, name="audit_export"),
    path("documents/<int:pk>/serial/", views.doc_serial, name="doc_serial"),
    path("reports/", views.reports, name="reports"),
    path("reports/<int:pk>/close/", views.report_close, name="report_close"),
    path("documents/", views.doc_list, name="doc_list"),
    path("documents/new/", views.doc_new, name="doc_new"),
    path("documents/new/<int:type_id>/", views.doc_new, name="doc_new_type"),
    path("documents/bulk/", views.doc_bulk, name="doc_bulk"),
    path("register/", views.legacy_new, name="legacy_new"),
    path("register/<int:type_id>/", views.legacy_new, name="legacy_new_type"),
    path("documents/<int:pk>/scan/", views.doc_scan, name="doc_scan"),
    path("import/<int:type_id>/", views.doc_import, name="doc_import"),
    path("import/<int:type_id>/template.csv", views.import_template, name="import_template"),
    path("documents/<int:pk>/", views.doc_detail, name="doc_detail"),
    path("documents/<int:pk>/edit/", views.doc_edit, name="doc_edit"),
    path("documents/<int:pk>/approve/", views.doc_approve, name="doc_approve"),
    path("documents/<int:pk>/reissue/", views.doc_reissue, name="doc_reissue"),
    path("documents/<int:pk>/revoke/", views.doc_revoke, name="doc_revoke"),
    path("documents/<int:pk>/delete/", views.doc_delete, name="doc_delete"),
    path("documents/<int:pk>/download/", views.doc_download, name="doc_download"),
]
