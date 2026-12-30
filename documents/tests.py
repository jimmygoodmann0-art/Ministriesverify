import uuid

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from ministries.models import Ministry
from .duplicates import find_duplicates
from .models import Document, DocumentType
from .numbering import assign_number
from .payments import clean_ref, find_payment_reuse, method_name, build_receipt_pdf

User = get_user_model()


def make_world():
    ministry = Ministry.objects.create(name="Test Municipality", slug="test-muni")
    dt = DocumentType.objects.create(
        ministry=ministry, name="Birth Certificate", layout="letter",
        layout_config={"auto_number": {"key": "registration_no", "prefix": "TST-BC"},
                       "duplicate_keys": ["dob", "mother_name"]})
    maker = User.objects.create_user("maker", password="x")
    checker = User.objects.create_user("checker", password="x")
    return ministry, dt, maker, checker


class NumberingTests(TestCase):
    def test_numbers_increase_and_are_not_reused(self):
        ministry, dt, maker, _ = make_world()
        year = timezone.now().year
        docs = []
        for i in range(3):
            d = Document.objects.create(ministry=ministry, doc_type=dt, holder_name=f"P{i}", created_by=maker, data={})
            assign_number(d)
            d.save()
            docs.append(d)
        numbers = [d.data["registration_no"] for d in docs]
        self.assertEqual(numbers, [f"TST-BC-{year}-00000{n}" for n in (1, 2, 3)])

    def test_existing_number_is_kept(self):
        ministry, dt, maker, _ = make_world()
        d = Document.objects.create(ministry=ministry, doc_type=dt, holder_name="A", created_by=maker,
                                    data={"registration_no": "OLD-1"})
        self.assertIsNone(assign_number(d))
        self.assertEqual(d.data["registration_no"], "OLD-1")


class DuplicateTests(TestCase):
    def test_same_person_is_flagged_but_other_mother_is_not(self):
        ministry, dt, maker, _ = make_world()
        data = {"dob": "2020-01-01", "mother_name": "Hodan Ali"}
        Document.objects.create(ministry=ministry, doc_type=dt, holder_name="Abdi Nur", created_by=maker, data=data)
        self.assertEqual(len(find_duplicates(dt, "abdi nur", data)), 1)
        self.assertEqual(find_duplicates(dt, "Abdi Nur", {**data, "mother_name": "Other Person"}), [])


class ApprovalRuleTests(TestCase):
    def test_creator_cannot_approve_own_document(self):
        ministry, dt, maker, _ = make_world()
        d = Document.objects.create(ministry=ministry, doc_type=dt, holder_name="A", created_by=maker, data={})
        with self.assertRaises(ValidationError):
            d.approve(maker)

    def test_online_application_needs_staff_acceptance(self):
        ministry, dt, maker, checker = make_world()
        d = Document.objects.create(ministry=ministry, doc_type=dt, holder_name="A", created_by=maker,
                                    data={"online_application": "received"})
        with self.assertRaises(ValidationError):
            d.approve(checker)


class PaymentTests(TestCase):
    def test_transaction_id_cannot_be_reused(self):
        ministry, dt, maker, _ = make_world()
        Document.objects.create(ministry=ministry, doc_type=dt, holder_name="A", created_by=maker,
                                data={"payment_ref": "ab 12 34", "payment_method": "EVC Plus"})
        self.assertIsNotNone(find_payment_reuse({"payment_ref": "AB1234", "payment_method": "Zaad"}))
        self.assertIsNone(find_payment_reuse({"payment_ref": "ZZ99", "payment_method": "Zaad"}))
        self.assertIsNone(find_payment_reuse({"payment_ref": "AB1234", "payment_method": "Cash"}))

    def test_helpers_and_receipt(self):
        self.assertEqual(clean_ref(" ab 12 "), "AB12")
        self.assertEqual(method_name("evc plus"), "EVC Plus")
        ministry, dt, maker, _ = make_world()
        d = Document.objects.create(ministry=ministry, doc_type=dt, holder_name="A", created_by=maker,
                                    data={"fee_paid": "5", "payment_method": "Zaad", "payment_ref": "T1"})
        self.assertTrue(build_receipt_pdf(d).startswith(b"%PDF"))


class MigrationTests(TestCase):
    def test_every_model_change_has_a_migration(self):
        from django.core.management import call_command
        call_command("makemigrations", check=True, dry_run=True, verbosity=0)  # exits with an error if one is missing
