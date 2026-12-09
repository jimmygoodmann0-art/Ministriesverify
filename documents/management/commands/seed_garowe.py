"""Create the Garowe Local Government tenant: logo, colour and the Birth Certificate template (framed certificate,
Somali/English, automatic registration numbers GRW-BD-<year>-<number>). Safe to run repeatedly.

  python manage.py seed_garowe                 tenant + template only
  python manage.py seed_garowe --demo-staff    also demo accounts garowe_issuer / garowe_approver / garowe_admin
"""
import os
import secrets
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction

from documents.models import DocumentType
from ministries.models import Membership, Ministry

LOGO = Path(__file__).resolve().parents[3] / "ministries" / "assets" / "garowe_logo.png"

FIELDS = {
    "birth_date": {"type": "date", "label": "Taariikhda Dhalashada"},
    "birth_place": {"type": "text", "label": "Goobta Dhalashada"},
    "sex": {"type": "choice", "label": "Jinsiga", "choices": ["Lab", "Dheddig"]},
    "father_name": {"type": "text", "label": "Magaca Aabbaha"},
    "mother_name": {"type": "text", "label": "Magaca Hooyada"},
}

LAYOUT = {
    "field_order": ["birth_date", "birth_place", "sex", "father_name", "mother_name"],
    "cert_head_so": "DOWLADDA PUNTLAND\nEE SOOMAALIYA",
    "cert_sub_so": "Dowladda Hoose ee\nDegmada Garowe",
    "cert_head_en": "PUNTLAND STATE OF SOMALIA",
    "cert_sub_en": "Garowe Local Government",
    "cert_title_so": "SHAHAADADA DHALASHADA",
    "cert_title_en": "BIRTH CERTIFICATE",
    "cert_name_label": "Magaca Buuxa",
    "cert_number_label": "Diiwaangelinta No.",
    "cert_date_label": "Taariikhda la bixiyay",
    # CONFIRM with the municipality who signs birth certificates, then edit in Portal > Design
    "cert_sig_so": "Duqa Degmada Garowe",
    "cert_sig_en": "Mayor of Garowe",
    "cert_stamp_top": "DOWLADDA HOOSE EE DEGMADA GAROWE",
    "cert_stamp_bottom": "GAROWE LOCAL GOVERNMENT",
    "cert_show_stamp": True,
    "cert_show_watermark": True,
    "show_logo": True,
}


class Command(BaseCommand):
    help = "Create the Garowe Local Government tenant and its Birth Certificate template."

    def add_arguments(self, parser):
        parser.add_argument("--demo-staff", action="store_true", help="Create demo issuer/approver/admin accounts")

    @transaction.atomic
    def handle(self, *args, **opts):
        m, created = Ministry.objects.get_or_create(
            slug="garowe-local-government",
            defaults={"name": "Garowe Local Government", "primary_color": "#1b4fc4",
                      "signatory_title": "Mayor of Garowe"})
        if not m.logo and LOGO.exists():
            m.logo.save("garowe-logo.png", ContentFile(LOGO.read_bytes()), save=True)
        dt, dt_created = DocumentType.objects.get_or_create(
            ministry=m, name="Birth Certificate",
            defaults={"layout": "certificate", "validity_days": None, "fields_schema": FIELDS,
                      "layout_config": LAYOUT, "number_format": "GRW-BD-{year}-{seq:06d}"})
        self.stdout.write(f"Garowe Local Government: {'created' if created else 'already there'}; "
                          f"Birth Certificate template: {'created' if dt_created else 'already there'}.")

        if opts["demo_staff"]:
            User = get_user_model()
            password = os.environ.get("DEMO_PASSWORD") or secrets.token_urlsafe(10)
            for role in ("issuer", "approver", "admin"):
                username = f"garowe_{role}"
                user, new = User.objects.get_or_create(username=username)
                if new:
                    user.set_password(password)
                    user.save()
                    self.stdout.write(f"  account {username} / {password}")
                Membership.objects.get_or_create(user=user, ministry=m, role=role)
