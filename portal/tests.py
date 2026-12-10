from django.contrib.auth import get_user_model
from django.test import TestCase

from documents.models import Document, DocumentType
from ministries.models import Ministry, Membership
from verify.models import Report
from . import lang
from .alerts import compute_alerts
from .guide import build_guide_pdf
from .models import AuditLog

User = get_user_model()


class AlertTests(TestCase):
    def test_open_report_raises_a_high_alert(self):
        ministry = Ministry.objects.create(name="M", slug="m")
        dt = DocumentType.objects.create(ministry=ministry, name="T", layout="letter")
        user = User.objects.create_user("u", password="x")
        doc = Document.objects.create(ministry=ministry, doc_type=dt, holder_name="A", created_by=user,
                                      status=Document.Status.ACTIVE, data={})
        Report.objects.create(document=doc, reason="looks fake")
        titles = [a["title"] for a in compute_alerts(None)]
        self.assertTrue(any("public report" in t for t in titles))

    def test_missing_backup_is_flagged_for_the_whole_system(self):
        self.assertTrue(any("backup" in a["title"].lower() for a in compute_alerts(None)))


class SomaliReviewTests(TestCase):
    def test_correction_replaces_built_in_text_and_can_be_removed(self):
        user = User.objects.create_user("u", password="x")
        lang.save_override(user, "Documents", "Warqado")
        self.assertIn("Warqado", lang.to_somali("<h1>Documents</h1>"))
        lang.save_override(user, "Documents", "")
        self.assertIn(lang.SO["Documents"], lang.to_somali("<h1>Documents</h1>"))
        self.assertTrue(AuditLog.objects.filter(action="translation").exists())


class GuideTests(TestCase):
    def test_pdf_builds_in_both_languages(self):
        for code in ("so", "en"):
            self.assertTrue(build_guide_pdf(code).startswith(b"%PDF"))

    def test_guide_page_needs_login_and_loads_for_staff(self):
        self.assertEqual(self.client.get("/portal/guide/").status_code, 302)
        ministry = Ministry.objects.create(name="M", slug="m")
        user = User.objects.create_user("staff", password="x")
        Membership.objects.create(user=user, ministry=ministry, role="issuer")
        self.client.force_login(user)
        self.assertEqual(self.client.get("/portal/guide/?lang=en").status_code, 200)
