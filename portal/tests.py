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


class SectionTests(TestCase):
    def test_section_switch_splits_local_government_from_ministries(self):
        from ministries.groups import LOCAL, MINISTRIES, current_section
        from .access import visible_documents
        garowe = Ministry.objects.create(name="Garowe Local Government", slug="garowe-local-government")
        awq = Ministry.objects.create(name="Ministry of Endowments", slug="ministry-of-endowments")
        user = User.objects.create_user("both", password="x")
        for m in (garowe, awq):
            Membership.objects.create(user=user, ministry=m, role="issuer")
            dt = DocumentType.objects.create(ministry=m, name="T", layout="letter")
            Document.objects.create(ministry=m, doc_type=dt, holder_name=m.slug, created_by=user, data={})
        self.assertEqual(visible_documents(user).count(), 2)
        token = current_section.set(LOCAL)
        self.assertEqual([d.ministry.slug for d in visible_documents(user)], ["garowe-local-government"])
        current_section.reset(token)
        token = current_section.set(MINISTRIES)
        self.assertEqual([d.ministry.slug for d in visible_documents(user)], ["ministry-of-endowments"])
        current_section.reset(token)


class BrandingTests(TestCase):
    def test_each_group_gets_its_own_look(self):
        from .branding import brand_for
        self.assertEqual(brand_for({"garowe-local-government"}, "all")["key"], "local")
        self.assertEqual(brand_for({"ministry-of-endowments"}, "all")["key"], "ministries")
        both = {"garowe-local-government", "ministry-of-endowments"}
        self.assertIsNone(brand_for(both, "all"))
        self.assertEqual(brand_for(both, "ministries")["key"], "ministries")


class StaffPageTests(TestCase):
    def test_super_admin_creates_staff_and_org_admin_cannot_make_admins(self):
        garowe = Ministry.objects.create(name="Garowe Local Government", slug="garowe-local-government")
        boss = User.objects.create_superuser("boss", password="x")
        self.client.force_login(boss)
        r = self.client.post("/portal/staff/", {"action": "create", "username": "reg1", "ministry": garowe.pk,
                                                "role": "issuer", "first_name": "Reg", "last_name": "One"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(Membership.objects.filter(user__username="reg1", ministry=garowe, role="issuer").exists())
        org_admin = User.objects.create_user("orgadmin", password="x")
        Membership.objects.create(user=org_admin, ministry=garowe, role="admin")
        self.client.force_login(org_admin)
        self.client.post("/portal/staff/", {"action": "create", "username": "reg2", "ministry": garowe.pk, "role": "admin"})
        self.assertFalse(User.objects.filter(username="reg2").exists())


class SessionLimitTests(TestCase):
    def test_session_ends_after_maximum_time(self):
        import time
        from django.test import override_settings
        ministry = Ministry.objects.create(name="M", slug="m")
        user = User.objects.create_user("s", password="x")
        Membership.objects.create(user=user, ministry=ministry, role="issuer")
        self.client.force_login(user)
        self.assertEqual(self.client.get("/portal/").status_code, 200)
        session = self.client.session
        session["login_at"] = int(time.time()) - 13 * 3600
        session.save()
        r = self.client.get("/portal/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("expired=1", r["Location"])
