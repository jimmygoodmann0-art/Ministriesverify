from django.urls import path
from . import views

app_name = "api"

urlpatterns = [
    path("document-types/", views.document_types, name="types"),
    path("statistics/", views.statistics, name="statistics"),
    path("documents/", views.create_document, name="create"),
    path("documents/<uuid:public_id>/", views.document_detail, name="detail"),
    path("documents/<uuid:public_id>/pdf/", views.document_pdf, name="pdf"),
    path("documents/<uuid:public_id>/revoke/", views.document_revoke, name="revoke"),
]
