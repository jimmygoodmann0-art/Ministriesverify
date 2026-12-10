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
