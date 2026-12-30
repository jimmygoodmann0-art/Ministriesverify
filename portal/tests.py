from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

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


@override_settings(REQUIRE_2FA="off")  # these sign in as a super admin; two-factor is not what they test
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


class PaperControlFirstTests(TestCase):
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
        add_lost(user, "A0001000", "A0001100", "stolen", ministry_id=ministry.pk)
        entry = lost_entries(force=True)[0]
        self.assertEqual([d.pk for d in affected_documents(entry)], [printed.pk])
        self.assertIn("lost or stolen", record_print(fresh, "A0001075", user))
        from .paper import lost_entry_for
        self.assertIsNone(lost_entry_for("A0001075", other.pk))  # another organisation's stock is unaffected
        self.assertIsNone(record_print(fresh, "A0002000", user))
        fresh.refresh_from_db()
        self.assertEqual(fresh.data["paper_serial"], "A0002000")
        self.assertIn("printed_at", fresh.data)


class ReportFollowUpFirstTests(TestCase):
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


@override_settings(REQUIRE_2FA="off")  # these sign in as a super admin; two-factor is not what they test
class OrganisationFirstTests(TestCase):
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


@override_settings(REQUIRE_2FA="off")  # these sign in as a super admin; two-factor is not what they test
class StaffWorkTests(TestCase):
    """Dashboard, search, menu and edit pages."""
    def setUp(self):
        self.org = Ministry.objects.create(name="Garowe Local Government", slug="garowe-local-government")
        self.other = Ministry.objects.create(name="Ministry of Health", slug="ministry-of-health")
        self.dt = DocumentType.objects.create(
            ministry=self.org, name="Birth Certificate", layout="letter",
            fields_schema={"father_name": {"type": "text", "label": "Father's name (Magaca Aabbaha)"}})
        self.issuer, self.approver, self.admin = (self.person(r) for r in ("issuer", "approver", "admin"))
        self.root = User.objects.create_superuser("root", password="x")

    def person(self, role, org=None):
        user = User.objects.create_user(f"{role}1", password="x")
        Membership.objects.create(user=user, ministry=org or self.org, role=role)
        return user

    def doc(self, name, status="draft", **data):
        return Document.objects.create(ministry=self.org, doc_type=self.dt, holder_name=name,
                                       created_by=self.issuer, status=status, data=data)

    def names(self, query):
        return {d.holder_name for d in self.client.get("/portal/documents/", query).context["page"]}

    def menu(self, user):
        self.client.force_login(user)
        return [i["name"] for g in self.client.get("/portal/").context["menu"] for i in g["items"]]

    def test_menu_shows_each_role_only_its_pages_once_and_they_all_open(self):
        menus = {u: self.menu(u) for u in (self.issuer, self.approver, self.admin, self.root)}
        self.assertNotIn("staff", menus[self.issuer])
        self.assertNotIn("doc_new", menus[self.approver])
        self.assertIn("staff", menus[self.admin])
        self.assertNotIn("organisations", menus[self.admin])
        self.assertIn("organisations", menus[self.root])
        from django.urls import reverse
        for user, names in menus.items():
            self.assertEqual(len(names), len(set(names)))
            self.client.force_login(user)
            for name in names:
                self.assertEqual(self.client.get(reverse(f"portal:{name}")).status_code, 200, (user.username, name))

    def test_dashboard_counts_only_what_the_person_can_act_on(self):
        self.doc("Ready")
        self.doc("Undecided", online_application="received")
        self.doc("Refused", online_application="rejected")
        self.doc("Taken by approver", online_application="accepted", accepted_by=self.approver.pk)
        self.doc("Taken by issuer", online_application="accepted", accepted_by=self.issuer.pk)
        self.doc("Unprinted", "active")
        self.doc("Printed", "active", printed_at="2026-12-01T10:00:00")

        def todo(user):
            self.client.force_login(user)
            r = self.client.get("/portal/")
            return {label: n for n, label, _ in r.context["todo"]}, {d.holder_name for d in r.context["awaiting"]}
        self.assertEqual(todo(self.approver), ({"To approve": 2}, {"Ready", "Taken by issuer"}))
        self.assertEqual(todo(self.issuer), ({"Online applications to check": 1, "Certificates to print": 1}, set()))
        self.assertEqual(self.names({"status": "draft"}), {"Ready", "Taken by approver", "Taken by issuer"})

    def test_search_by_number_phone_and_short_code(self):
        a = self.doc("Axmed", "active", registration_no="GAR-BC-2026-000123", contact_phone="+252 90 712 3456")
        Document.objects.filter(pk=a.pk).update(short_code="ABCD-EFGH-JKLM")
        self.doc("Faadumo", "active", registration_no="GAR-BC-2026-000124")
        self.client.force_login(self.issuer)
        for q in ("axmed", "000123", "0907123456", "907 123 456", "abcdefghjklm", "ABCD-EFGH"):
            self.assertEqual(self.names({"q": q}), {"Axmed"}, q)
        self.assertEqual(self.names({"q": "nobody"}), set())

    def test_filters_and_bad_input(self):
        self.doc("Axmed")
        self.client.force_login(self.issuer)
        self.assertEqual(self.names({"type": self.dt.pk, "org": self.org.pk, "from": "2020-01-01"}), {"Axmed"})
        self.assertEqual(self.names({"to": "2020-01-01"}), set())
        self.assertEqual(self.names({"org": self.other.pk}), set())
        self.assertEqual(self.names({"from": "2026-02-31", "to": "x", "type": "x", "org": "x"}), {"Axmed"})

    def test_labels_replace_internal_names_and_codes(self):
        d = self.doc("Axmed", father_name="Cali", online_application="received", tracking_no="APP-1")
        self.client.force_login(self.issuer)
        page = self.client.get("/portal/applications/")
        self.assertContains(page, "Magaca Aabbaha")
        self.assertNotContains(page, "father_name")
        detail = self.client.get(f"/portal/documents/{d.pk}/")
        self.assertContains(detail, "Application received")
        self.assertContains(detail, "Review application")
        self.assertNotContains(detail, "NOT_ISSUED<")

    def test_person_who_accepted_an_application_is_not_offered_approval(self):
        d = self.doc("Axmed", online_application="accepted", accepted_by=self.approver.pk)
        self.client.force_login(self.approver)
        self.assertNotContains(self.client.get(f"/portal/documents/{d.pk}/"), "Approve and issue</button>")

    def test_staff_edit_page_and_its_limits(self):
        outsider = User.objects.create_user("outsider", password="x")
        Membership.objects.create(user=outsider, ministry=self.other, role="issuer")
        self.client.force_login(self.admin)
        url = f"/portal/staff/{self.issuer.pk}/"
        self.client.post(url, {"action": "details", "first_name": "Cali", "last_name": "Nuur", "email": "bad"})
        self.issuer.refresh_from_db()
        self.assertEqual(self.issuer.first_name, "")
        self.client.post(url, {"action": "details", "first_name": "Cali", "last_name": "Nuur", "email": "a@example.com"})
        self.issuer.refresh_from_db()
        self.assertEqual((self.issuer.get_full_name(), self.issuer.email), ("Cali Nuur", "a@example.com"))
        self.client.post(url, {"action": "add_role", "ministry": self.org.pk, "role": "admin"})
        self.assertFalse(Membership.objects.filter(user=self.issuer, role="admin").exists())
        page = self.client.post(url, {"action": "reset"})
        self.issuer.refresh_from_db()
        self.assertTrue(self.issuer.check_password(page.context["new_password"]))
        for pk in (outsider.pk, self.root.pk):
            self.assertEqual(self.client.get(f"/portal/staff/{pk}/").status_code, 404)
            self.assertEqual(self.client.post(f"/portal/staff/{pk}/", {"action": "reset"}).status_code, 404)
        self.client.post(f"/portal/staff/{self.admin.pk}/", {"action": "toggle"})
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)
        self.client.force_login(self.issuer)
        self.assertEqual(self.client.get("/portal/staff/new/").status_code, 403)

    def test_refused_staff_form_keeps_what_was_typed(self):
        self.client.force_login(self.admin)
        r = self.client.post("/portal/staff/new/", {"username": "no spaces", "first_name": "Hodan",
                                                    "ministry": self.org.pk, "role": "issuer"})
        self.assertContains(r, 'value="Hodan"')

    def test_organisation_edit_saves_all_or_nothing(self):
        from .paper import set_org_prefix
        set_org_prefix(self.root, self.other.pk, "MOH-")
        url = f"/portal/organisations/{self.org.pk}/"
        form = {"name": "Garowe City", "primary_color": "#0b5d3b", "is_active": "on", "serial_prefix": "MOH-1"}
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(url, form).status_code, 403)
        self.client.force_login(self.root)
        self.client.post(url, form)
        self.org.refresh_from_db()
        self.assertEqual(self.org.name, "Garowe Local Government")
        self.client.post(url, {**form, "serial_prefix": "GAR-"})
        self.org.refresh_from_db()
        self.assertEqual((self.org.name, self.org.slug), ("Garowe City", "garowe-local-government"))


class DesignPageTests(TestCase):
    def setUp(self):
        self.org = Ministry.objects.create(name="M", slug="m", primary_color="#112233")
        self.admin = User.objects.create_user("a", password="x")
        Membership.objects.create(user=self.admin, ministry=self.org, role="admin")
        self.fields = {k: "text" for k in ("id_number", "dob", "district", "sex", "blood", "phone")}
        self.client.force_login(self.admin)

    def make(self, layout, **config):
        return DocumentType.objects.create(ministry=self.org, name=layout, layout=layout,
                                           fields_schema=self.fields, layout_config=config)

    def test_card_fields_keep_the_order_sent_and_colour_can_follow_the_organisation(self):
        dt = self.make("card", front_fields="dob,id_number", accent_color="#445566")
        url = f"/portal/design/{dt.pk}/"
        form = self.client.get(url).context["form"]
        self.assertEqual([k for k, _ in form.fields["front_fields"].choices][:2], ["dob", "id_number"])
        self.client.post(url, {"front_fields": ["sex", "dob"], "org_color": "on", "accent_color": "#445566"})
        dt.refresh_from_db()
        self.assertEqual(dt.layout_config["front_fields"], "sex,dob")
        self.assertNotIn("accent_color", dt.layout_config)
        r = self.client.post(url, {"front_fields": list(self.fields), "accent_color": "#445566"})
        self.assertContains(r, "room for five")
        r = self.client.post(url, {"accent_color": "#abcdef", "action": "preview"})
        self.assertRedirects(r, url)
        dt.refresh_from_db()
        self.assertEqual(dt.layout_config["accent_color"], "#abcdef")
        self.assertNotIn("front_fields", dt.layout_config)

    def test_certificate_hidden_fields_and_other_settings_are_kept(self):
        dt = self.make("letter", style="certificate", rows=[["A", "dob"]], public_hide=["dob", "old_key"])
        url = f"/portal/design/{dt.pk}/"
        self.assertEqual(self.client.get(url).context["form"].fields["public_hide"].initial, ["dob", "old_key"])
        self.client.post(url, {"public_hide": ["dob", "sex"], "org_color": "on"})
        dt.refresh_from_db()
        self.assertEqual(dt.layout_config["public_hide"], ["dob", "sex"])
        self.assertEqual(dt.layout_config["rows"], [["A", "dob"]])
        self.assertEqual(self.client.get(url + "preview/")["X-Frame-Options"], "SAMEORIGIN")
        self.assertEqual(self.client.get(url)["X-Frame-Options"], "DENY")


class SomaliCoverageTests(TestCase):
    def test_questions_patterns_and_apostrophes_are_translated(self):
        from pathlib import Path
        import re
        for f in (Path(__file__).parent / "templates" / "portal").glob("*.html"):
            text = f.read_text(encoding="utf-8")
            self.assertNotIn("return confirm", text)
            for q in re.findall(r'data-confirm="([^"{]+)"', text):
                self.assertIn(q, lang.SO, f.name)
        self.assertIn("Bogga 2 ee 5", lang.to_somali("<span>Page 2 of 5</span>"))
        self.assertIn(lang.SO["Use the organisation's own colour"],
                      lang.to_somali("<b>Use the organisation&#x27;s own colour</b>"))
        self.assertIn(lang.SO["Delete this draft?"], lang.to_somali('<b data-confirm="Delete this draft?">x</b>'))


@override_settings(REQUIRE_2FA="off")
class EmptySystemTests(TestCase):
    def test_super_admin_can_open_every_page_before_any_organisation_exists(self):
        from django.urls import reverse
        self.client.force_login(User.objects.create_superuser("first", password="x"))
        menu = self.client.get("/portal/").context["menu"]
        for name in (i["name"] for g in menu for i in g["items"]):
            r = self.client.get(reverse(f"portal:{name}"))
            if name in ("exports", "design_list"):  # these need an organisation and say so
                self.assertEqual(r.status_code, 403, name)
            else:
                self.assertEqual(r.status_code, 200, name)


class ProfileAndSettingsTests(TestCase):
    def setUp(self):
        org = Ministry.objects.create(name="Ministry of Health", slug="ministry-of-health")
        self.user = User.objects.create_user("hodan.ali", password="x", first_name="Hodan", last_name="Ali")
        Membership.objects.create(user=self.user, ministry=org, role="approver")
        self.client.force_login(self.user)

    def test_staff_see_their_profile_but_cannot_rename_themselves(self):
        page = self.client.get("/portal/account/")
        self.assertEqual((page.context["me"]["initials"], page.context["me"]["role"]), ("HA", "Approver"))
        self.assertContains(page, "Ministry of Health")
        self.client.post("/portal/account/", {"first_name": "Other", "email": "h@example.com", "is_superuser": "on"})
        self.user.refresh_from_db()
        self.assertEqual((self.user.first_name, self.user.email, self.user.is_superuser), ("Hodan", "h@example.com", False))
        self.assertContains(self.client.post("/portal/account/", {"email": "bad"}), "does not look right")
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "h@example.com")

    @override_settings(REQUIRE_2FA="off")
    def test_super_admin_can_set_their_own_name(self):
        root = User.objects.create_superuser("superadmin", password="x")
        self.client.force_login(root)
        self.assertEqual(self.client.get("/portal/").context["me"]["initials"], "S")
        self.client.post("/portal/account/", {"first_name": "Ahmed", "last_name": "Nur", "email": ""})
        root.refresh_from_db()
        self.assertEqual(root.get_full_name(), "Ahmed Nur")

    def test_sign_ins_are_only_your_own(self):
        AuditLog.objects.create(user=self.user, action="login", detail="dev:1 Mozilla/5.0 (Windows NT 10.0) Chrome/130 Safari/537")
        AuditLog.objects.create(user=None, action="login", detail="dev:2 Firefox/1 Linux")
        devices = [s["device"] for s in self.client.get("/portal/account/").context["sign_ins"]]
        self.assertIn("Chrome, Windows", devices)
        self.assertNotIn("Firefox, Linux", devices)

    def test_settings_page_and_menu(self):
        page = self.client.get("/portal/account/settings/?plang=so")
        self.assertContains(page, lang.SO["Side menu"])
        self.assertNotContains(self.client.get("/portal/"), "Federal &amp; State")
        self.client.logout()
        self.assertEqual(self.client.get("/portal/account/").status_code, 302)
