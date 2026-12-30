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


class PuntlandWordingTests(TestCase):
    def test_old_wording_is_replaced_and_staff_wording_is_kept(self):
        from importlib import import_module
        reword = import_module("documents.migrations.0002_puntland_wording").reword
        new = reword({"header_left": ["DOWLADDA PUNTLAND", "EE SOOMAALIYA", "Wasaaradda X"],
                      "header_right": ["PUNTLAND STATE OF SOMALIA", "Ministry X"], "stamp_top": "DOWLADDA PUNTLAND EE SOOMAALIYA",
                      "letter_subtitle": "Our own line", "rows": [["A", "dob"]]})
        self.assertEqual(new, {"header_left": ["DOWLADDA PUNTLAND", "Wasaaradda X"],
                               "header_right": ["PUNTLAND GOVERNMENT", "Ministry X"], "stamp_top": "DOWLADDA PUNTLAND",
                               "letter_subtitle": "Our own line", "rows": [["A", "dob"]]})

    def test_new_document_types_do_not_use_the_old_wording(self):
        from io import StringIO
        from django.core.management import call_command
        from .render import DEFAULT_CFG
        call_command("seed_garowe", stdout=StringIO())
        text = str(DEFAULT_CFG) + " ".join(str(c) for c in DocumentType.objects.values_list("layout_config", flat=True))
        for old in ("SOMALIA", "SOOMAALIYA", "Somalia", "STATE OF"):
            self.assertNotIn(old, text)


class FieldOrderTests(TestCase):
    def test_questions_follow_the_certificate_not_the_database(self):
        ministry = Ministry.objects.create(name="M", slug="m")
        scrambled = {k: "text" for k in ("dob", "sex", "fee_paid", "father_name", "place_of_birth")}
        dt = DocumentType(ministry=ministry, name="T", fields_schema=scrambled, layout_config={
            "rows": [["Name", "@name"], ["Born", "dob"], ["Place", "place_of_birth"], ["Sex", "sex"], ["Father", "father_name"]]})
        self.assertEqual(list(dt.ordered_fields), ["dob", "place_of_birth", "sex", "father_name", "fee_paid"])
        dt.layout_config["field_order"] = ["sex", "gone"]
        self.assertEqual(list(dt.ordered_fields)[:2], ["sex", "dob"])
        self.assertEqual(set(dt.ordered_fields), set(scrambled))

    def test_seeded_birth_certificate_asks_in_order_after_an_upgrade(self):
        from io import StringIO
        from django.core.management import call_command
        call_command("seed_garowe", stdout=StringIO())
        dt = DocumentType.objects.get(name="Birth Certificate")
        dt.layout_config = {k: v for k, v in dt.layout_config.items() if k != "field_order"} | {"seed_version": 6, "title_en": "Ours"}
        dt.save()
        call_command("seed_garowe", stdout=StringIO())
        dt.refresh_from_db()
        self.assertEqual(list(dt.ordered_fields)[:5], ["dob", "place_of_birth", "sex", "father_name", "mother_name"])
        self.assertEqual(dt.layout_config["title_en"], "Ours")  # what staff changed is kept
