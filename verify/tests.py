from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from documents.models import Document, DocumentType
from documents.signing import make_token
from ministries.models import Ministry

User = get_user_model()


class PublicPageTests(TestCase):
    def setUp(self):
        self.ministry = Ministry.objects.create(name="Test Municipality", slug="test-muni")
        self.dt = DocumentType.objects.create(ministry=self.ministry, name="Licence", layout="letter")
        self.user = User.objects.create_user("u", password="x")
        self.doc = Document.objects.create(
            ministry=self.ministry, doc_type=self.dt, holder_name="Abdi Nur", created_by=self.user,
            status=Document.Status.ACTIVE, issued_at=timezone.now(), short_code="ABCD-EFGH-JKLM", data={})

    def test_home_and_stats_load(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        r = self.client.get("/stats/")
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "Abdi Nur")  # no personal data on the public statistics page

    def test_valid_document_page(self):
        r = self.client.get(f"/v/{make_token(self.doc.public_id)}")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Abdi Nur")

    def test_forged_token_is_not_found_or_invalid(self):
        r = self.client.get("/scan/check?code=https://x/v/" + "0" * 32 + ".bad")
        self.assertEqual(r.status_code, 404)

    def test_offline_list_has_no_names(self):
        r = self.client.get("/scan/offline-list")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("Abdi", r.content.decode())
        self.assertEqual(len(r.json()["items"]), 1)


class ApplyAndTrackTests(TestCase):
    def setUp(self):
        ministry = Ministry.objects.create(name="Test Municipality", slug="test-muni")
        text = {k: "text" for k in ("a", "b", "c", "d", "registration_no")}
        self.dt = DocumentType.objects.create(
            ministry=ministry, name="Licence", layout="letter", layout_config={"public_apply": True, "title_so": "Shatiga"},
            fields_schema={**text, "contact_phone": "text"})
        self.url = f"/apply/{self.dt.pk}/"
        self.good = {"holder_name": "Abdi", "x_a": "1", "x_b": "2", "x_c": "3", "x_d": "4", "x_contact_phone": "+25290"}

    def test_form_is_split_into_steps_that_cover_every_question(self):
        r = self.client.get(self.url)
        steps = [[f.name for f in s["fields"]] for s in r.context["steps"]]
        self.assertEqual(steps, [["holder_name", "x_a", "x_b", "x_c"], ["x_d"], ["x_contact_phone"]])
        self.assertContains(self.client.get("/apply/?lang=so"), "Shatiga")

    def test_missing_answer_is_shown_and_nothing_is_saved(self):
        r = self.client.post(self.url, {**self.good, "x_d": ""})
        self.assertContains(r, "errorlist")
        self.assertEqual(Document.objects.count(), 0)

    def test_application_can_be_tracked_however_the_number_is_typed(self):
        r = self.client.post(self.url, self.good)
        number = r.context["tracking"]
        doc = Document.objects.get()
        for typed in (number, number.lower(), number[4:], f" {number.replace('-', ' ')} "):
            r = self.client.get("/track/", {"code": typed})
            self.assertEqual((r.context["state"], r.context["progress"]), ("received", 1), typed)
        self.assertNotContains(r, "Abdi")
        doc.data = {**doc.data, "online_application": "accepted"}
        doc.save()
        self.assertEqual(self.client.get("/track/", {"code": number}).context["progress"], 2)
        doc.status = "active"
        doc.save()
        self.assertEqual(self.client.get("/track/", {"code": number}).context["progress"], 3)
        self.assertEqual(self.client.get("/track/", {"code": "nope"}).context["state"], "notfound")
