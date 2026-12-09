"""Create the Garowe Local Government issuer and its Birth Certificate document type.

Real configuration, not demo data. Safe to run on every start: it only creates what is missing and never
overwrites a design or logo that staff have changed. No user accounts or passwords are created here.

Optionally attach EXISTING users to the municipality:
    python manage.py seed_garowe --issuer reg1 --approver reg2 --admin registrar
(Or add Memberships in /admin/. Super admins can already see and issue for every ministry.)
"""
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand

from documents.models import DocumentType
from ministries.models import Membership, Ministry

SLUG = "garowe-local-government"
LOGO = Path(__file__).resolve().parents[3] / "ministries" / "seed_assets" / "garowe_logo.png"

BIRTH_CERTIFICATE = dict(
    name="Birth Certificate",
    layout="letter",
    validity_days=None,  # a birth certificate does not expire
    fields_schema={
        "dob": {"type": "date", "label": "Date of birth (Taariikhda Dhalashada)"},
        "place_of_birth": {"type": "text", "label": "Place of birth (Goobta Dhalashada)"},
        "sex": {"type": "text", "label": "Sex (Jinsiga): Labka or Dheddig"},
        "father_name": {"type": "text", "label": "Father's name (Magaca Aabbaha)"},
        "mother_name": {"type": "text", "label": "Mother's name (Magaca Hooyada)"},
        "registration_no": {"type": "text", "label": "Registration No. (Diiwaangelinta No.)"},
    },
    layout_config={
        "style": "certificate",
        "title_so": "Shahaadada Dhalashada",
        "title_en": "Birth Certificate",
        "show_photo": False,
        "emblem": "puntland_arms",
        "header_left": ["DOWLADDA PUNTLAND", "EE SOOMAALIYA", "Wasaaradda Arrimaha Gudaha", "Iyo Federaalka"],
        "header_right": ["PUNTLAND STATE OF SOMALIA", "Ministry of Interior", "and Federal Affairs"],
        "stamp_top": "DOWLADDA PUNTLAND EE SOOMAALIYA",
        "stamp_bottom": "PUNTLAND STATE OF SOMALIA",
        "issue_place": "Garowe, Puntland",
        "seed_version": 2,
    },
)

OLD_SIGNATORY = "Diiwaangeliyaha Dhalashada / Civil Registrar"  # default of the first seed version


class Command(BaseCommand):
    help = "Create Garowe Local Government and its Birth Certificate type (idempotent)."

    def add_arguments(self, parser):
        for role in ("issuer", "approver", "admin"):
            parser.add_argument(f"--{role}", action="append", default=[],
                                help=f"Existing username to add as {role} (repeatable)")

    def handle(self, *args, **opts):
        ministry, created = Ministry.objects.get_or_create(slug=SLUG, defaults=dict(
            name="Garowe Local Government",
            primary_color="#1f4fb5",
            signatory_title="Duqa Degmada Garowe / Mayor of Garowe",
        ))
        if created:
            self.stdout.write("Created ministry: Garowe Local Government")
        elif ministry.signatory_title == OLD_SIGNATORY:  # still the untouched first-version default
            ministry.signatory_title = "Duqa Degmada Garowe / Mayor of Garowe"
            ministry.save(update_fields=["signatory_title"])
            self.stdout.write("Updated signatory title")
        if not ministry.logo and LOGO.exists():
            ministry.logo.save("garowe-logo.png", ContentFile(LOGO.read_bytes()), save=True)
            self.stdout.write("Saved Garowe logo")

        dt, made = DocumentType.objects.get_or_create(
            ministry=ministry, name=BIRTH_CERTIFICATE["name"],
            defaults={k: v for k, v in BIRTH_CERTIFICATE.items() if k != "name"})
        if made:
            self.stdout.write("Created document type: Birth Certificate")
        elif (dt.layout_config or {}).get("seed_version", 1) < BIRTH_CERTIFICATE["layout_config"]["seed_version"]:
            # upgrade a design created by an older seed: new seed values win, other saved keys are kept
            dt.layout_config = {**(dt.layout_config or {}), **BIRTH_CERTIFICATE["layout_config"]}
            dt.save(update_fields=["layout_config"])
            self.stdout.write("Upgraded Birth Certificate design")

        User = get_user_model()
        for role in ("issuer", "approver", "admin"):
            for username in opts[role]:
                user = User.objects.filter(username=username).first()
                if user is None:
                    self.stderr.write(f"  user '{username}' does not exist, skipped")
                    continue
                Membership.objects.get_or_create(user=user, ministry=ministry, role=role)
                self.stdout.write(f"  {username} -> {role}")
        self.stdout.write("Garowe Local Government is ready.")
