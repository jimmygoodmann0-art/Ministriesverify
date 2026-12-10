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


class PaperControlTests(TestCase):
    def test_lost_range_blocks_printing_and_flags_printed_certificates(self):
        from .paper import add_lost, affected_documents, lost_entries, record_print
        ministry = Ministry.objects.create(name="M", slug="m")
        dt = DocumentType.objects.create(ministry=ministry, name="T", layout="letter")
        user = User.objects.create_user("u", password="x")
        printed = Document.objects.create(ministry=ministry, doc_type=dt, holder_name="A", created_by=user,
                                          status=Document.Status.ACTIVE, data={"paper_serial": "A0001050"})
        fresh = Document.objects.create(ministry=ministry, doc_type=dt, holder_name="B", created_by=user,
                                        status=Document.Status.ACTIVE, data={})
        other = Ministry.objects.create(name="Other", slug="other")
        add_lost(user, "A0001000", "A0001100", "stolen", org=ministry.pk)
        entry = lost_entries(force=True)[0]
        self.assertEqual([d.pk for d in affected_documents(entry)], [printed.pk])
        self.assertIn("lost or stolen", record_print(fresh, "A0001075", user))
        from .paper import lost_entry_for
        self.assertIsNone(lost_entry_for("A0001075", other.pk))  # another organisation's stock is unaffected
        self.assertIsNone(record_print(fresh, "A0002000", user))
        fresh.refresh_from_db()
        self.assertEqual(fresh.data["paper_serial"], "A0002000")
        self.assertIn("printed_at", fresh.data)


class ReportFollowUpTests(TestCase):
    def test_reference_roundtrip_and_tamper(self):
        from verify.models import Report
        from verify.reports import make_reference, parse_reference, save_outcome, get_outcome
        ministry = Ministry.objects.create(name="M", slug="m")
        dt = DocumentType.objects.create(ministry=ministry, name="T", layout="letter")
        user = User.objects.create_user("u", password="x")
        doc = Document.objects.create(ministry=ministry, doc_type=dt, holder_name="A", created_by=user,
                                      status=Document.Status.ACTIVE, data={})
        rep = Report.objects.create(document=doc, reason="fake")
        ref = make_reference(rep)
        self.assertEqual(parse_reference(ref), rep.pk)
        self.assertIsNone(parse_reference(ref[:-1] + ("A" if ref[-1] != "A" else "B")))
        self.assertIsNone(get_outcome(rep))
        save_outcome(rep, user, "genuine", "checked with the registry")
        self.assertEqual(get_outcome(rep), ("genuine", "checked with the registry"))
        self.assertContains(self.client.get("/report-status/?ref=" + ref), "genuine")


class OrganisationTests(TestCase):
    def test_local_government_organisation_gets_lg_slug_and_group(self):
        from ministries.groups import LOCAL, group_of, local_slugs
        root = User.objects.create_superuser("root", password="x")
        self.client.force_login(root)
        self.client.post("/portal/organisations/", {"action": "create", "name": "Bosaso Local Government",
                                                    "kind": "local", "primary_color": "#0b5d3b"})
        org = Ministry.objects.get(name="Bosaso Local Government")
        self.assertTrue(org.slug.startswith("lg-"))
        local_slugs(force=True)
        self.assertEqual(group_of(org.slug), LOCAL)


class SerialPrefixTests(TestCase):
    def test_each_organisation_needs_its_own_prefix_and_sheets(self):
        from .paper import prefix_error, set_org_prefix
        a = Ministry.objects.create(name="A", slug="a")
        b = Ministry.objects.create(name="B", slug="b")
        user = User.objects.create_user("u", password="x")
        set_org_prefix(user, a.pk, "GAR-")
        with self.assertRaises(ValueError):
            set_org_prefix(user, b.pk, "GAR-1")  # overlaps with GAR-
        set_org_prefix(user, b.pk, "MOH-")
        self.assertIsNone(prefix_error("GAR-000123", a.pk))
        self.assertIn("start with GAR-", prefix_error("MOH-000123", a.pk))


class PaperControlTests(TestCase):
    def setUp(self):
        self.ministry = Ministry.objects.create(name="M", slug="m")
        self.dt = DocumentType.objects.create(ministry=self.ministry, name="T", layout="letter")
        self.user = User.objects.create_user("p", password="x")

    def _doc(self, **data):
        return Document.objects.create(ministry=self.ministry, doc_type=self.dt, holder_name="A", created_by=self.user,
                                       status=Document.Status.ACTIVE, data=data)

    def test_range_matching_and_printing_rules(self):
        from . import paper
        paper.add_lost(self.user, "A0001000", "A0001010", "stolen")
        paper.add_stock(self.user, "A0001000", "A0001999", self.ministry.pk)
        self.assertIsNotNone(paper.lost_entry_for("a0001005"))
        self.assertIsNone(paper.lost_entry_for("A0001011"))
        self.assertIsNone(paper.lost_entry_for("B0001005"))
        doc = self._doc()
        self.assertIn("lost or stolen", paper.record_print(doc, "A0001005", self.user))
        self.assertIn("not in a batch", paper.record_print(doc, "A0002000", self.user))
        self.assertIsNone(paper.record_print(doc, "A0001500", self.user))
        self.assertIn("printed_at", Document.objects.get(pk=doc.pk).data)
        other = self._doc()
        self.assertIn("already recorded", paper.record_print(other, "A0001500", self.user))
        summary = paper.stock_summary(self.ministry.pk)[0]
        self.assertEqual((summary["total"], summary["printed"], summary["lost_unused"], summary["left"]), (1000, 1, 11, 988))

    def test_certificates_already_printed_on_lost_paper_are_found(self):
        from . import paper
        doc = self._doc(paper_serial="A0005005")
        paper.add_lost(self.user, "A0005000", "A0005010", "")
        entry = paper.lost_entries(force=True)[0]
        self.assertEqual([d.pk for d in paper.affected_documents(entry)], [doc.pk])
        paper.clear_lost(self.user, entry["id"])
        self.assertEqual(paper.lost_entries(force=True), [])


class ReportFollowUpTests(TestCase):
    def test_reference_roundtrip_and_forgery(self):
        from verify.reports import make_reference, parse_reference
        ministry = Ministry.objects.create(name="M", slug="m")
        dt = DocumentType.objects.create(ministry=ministry, name="T", layout="letter")
        user = User.objects.create_user("r", password="x")
        doc = Document.objects.create(ministry=ministry, doc_type=dt, holder_name="A", created_by=user, data={})
        rep = Report.objects.create(document=doc, reason="fake")
        ref = make_reference(rep)
        self.assertEqual(parse_reference(ref.lower()), rep.pk)
        self.assertIsNone(parse_reference("RPT-%05d-0000" % rep.pk) if not ref.endswith("-0000") else None)
        self.assertEqual(self.client.get("/report-status/?ref=" + ref).status_code, 200)


class OrganisationTests(TestCase):
    def test_local_government_slug_prefix_is_grouped_as_local(self):
        from ministries.groups import group_of, local_slugs
        Ministry.objects.create(name="Bosaso Local Government", slug="lg-bosaso")
        local_slugs(force=True)
        self.assertEqual(group_of("lg-bosaso"), "local")
        self.assertEqual(group_of("ministry-of-health"), "ministries")


class StatisticsKeyTests(TestCase):
    def test_statistics_key_reads_only_statistics(self):
        from api.auth import STATS_PREFIX
        from api.models import ApiKey, hash_key
        ministry = Ministry.objects.create(name="M", slug="m")
        ApiKey.objects.create(ministry=ministry, name=STATS_PREFIX + "Statistics Office", prefix="pv_test",
                              key_hash=hash_key("pv_test_key"))
        auth = {"HTTP_AUTHORIZATION": "Bearer pv_test_key"}
        r = self.client.get("/api/v1/statistics/", **auth)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["issued"]["total"], 0)
        self.assertEqual(self.client.get("/api/v1/document-types/", **auth).status_code, 403)
