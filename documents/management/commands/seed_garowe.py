"""Create the Garowe Local Government issuer and its municipal document types.

Real configuration, not demo data. Safe to run on every start: it creates what is missing, upgrades types created by an
older version of this command (keeping other saved design settings), and never touches documents. No user accounts or
passwords are created here.

Optionally attach EXISTING users to the municipality:
    python manage.py seed_garowe --issuer reg1 --approver reg2 --admin registrar
(Or add Memberships in /admin/. Super admins can already see and issue for every ministry.)
"""
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand

from documents.models import Document, DocumentType
from ministries.models import Membership, Ministry

SLUG = "garowe-local-government"
AWQAAF_SLUG = "ministry-of-endowments"
LOGO = Path(__file__).resolve().parents[3] / "ministries" / "seed_assets" / "garowe_logo.png"
OLD_SIGNATORY = "Diiwaangeliyaha Dhalashada / Civil Registrar"  # default of the first seed version
SEED_VERSION = 6

HEADER = {
    "style": "certificate",
    "show_photo": False,
    "emblem": "puntland_arms",
    "header_left": ["DOWLADDA PUNTLAND", "EE SOOMAALIYA", "Wasaaradda Arrimaha Gudaha", "Iyo Federaalka"],
    "header_right": ["PUNTLAND STATE OF SOMALIA", "Ministry of Interior", "and Federal Affairs"],
    "stamp_top": "DOWLADDA PUNTLAND EE SOOMAALIYA",
    "stamp_bottom": "PUNTLAND STATE OF SOMALIA",
    "issue_place": "Garowe, Puntland",
}

HEADER_AWQAAF = {**HEADER,
    "header_left": ["DOWLADDA PUNTLAND", "EE SOOMAALIYA", "Wasaaradda Awqaafta iyo", "Arrimaha Diinta"],
    "header_right": ["PUNTLAND STATE OF SOMALIA", "Ministry of Endowments", "and Religious Affairs"],
}

# Optional on every type: kept on the record, never printed unless a row asks for it.
EXTRA_FIELDS = {
    "receipt_no": {"type": "text", "required": False, "label": "Receipt No. (from billing, not printed)"},
    "fee_paid": {"type": "text", "required": False, "label": "Fee paid, USD (not printed)"},
    "payment_method": {"type": "text", "required": False,
                       "label": "Payment method: EVC Plus, Zaad, eDahab or Cash (not printed)"},
    "payment_ref": {"type": "text", "required": False,
                    "label": "Mobile money transaction ID from the SMS (not printed; cannot be used twice)"},
    "contact_phone": {"type": "text", "required": False,
                      "label": "Contact phone with country code, e.g. +252... (for WhatsApp/SMS, not printed)"},
}


def _f(label, kind="text", required=True):
    return {"type": kind, "label": label, "required": required}


def _type(name, so, en, fields, rows, prefix, dup_keys, validity=None, header=None, version=SEED_VERSION, apply=True,
          layout="letter", extra=None):
    number_label = "Licence No." if validity else "Registration No."
    fields = {**fields,
              "registration_no": _f(f"{number_label} (assigned automatically when approved)", required=False),
              **EXTRA_FIELDS}
    base = (header or HEADER) if layout == "letter" else {}
    return dict(
        name=name, layout=layout, validity_days=validity, fields_schema=fields,
        layout_config={**base, **(extra or {}), "title_so": so, "title_en": en, "rows": rows,
                       "auto_number": {"key": "registration_no", "prefix": prefix},
                       "duplicate_keys": dup_keys, "public_apply": apply, "seed_version": version})


TYPES = [
    _type("Birth Certificate", "Shahaadada Dhalashada", "Birth Certificate",
          {"dob": _f("Date of birth (Taariikhda Dhalashada)", "date"),
           "place_of_birth": _f("Place of birth (Goobta Dhalashada)"),
           "sex": _f("Sex (Jinsiga): Lab or Dheddig"),
           "father_name": _f("Father's name (Magaca Aabbaha)"),
           "mother_name": _f("Mother's name (Magaca Hooyada)")},
          [["Magaca Buuxa", "@name"], ["Taariikhda Dhalashada", "dob"], ["Goobta Dhalashada", "place_of_birth"],
           ["Jinsiga", "sex"], ["Magaca Aabbaha", "father_name"], ["Magaca Hooyada", "mother_name"],
           ["Diiwaangelinta No.", "registration_no"]],
          "GAR-BC", ["dob", "mother_name"]),
    _type("Death Certificate", "Shahaadada Dhimashada", "Death Certificate",
          {"date_of_death": _f("Date of death", "date"), "place_of_death": _f("Place of death"),
           "dob": _f("Date of birth", "date", required=False), "sex": _f("Sex (Lab or Dheddig)"),
           "father_name": _f("Father's name", required=False),
           "informant_name": _f("Name of person reporting the death"),
           "birth_certificate_no": _f("Birth certificate registration No. (marks the birth record as deceased)",
                                     required=False)},
          [["Magaca Dhintay", "@name"], ["Taariikhda Dhimashada", "date_of_death"],
           ["Goobta Dhimashada", "place_of_death"], ["Taariikhda Dhalashada", "dob"], ["Jinsiga", "sex"],
           ["Magaca Aabbaha", "father_name"], ["Soo Wargeliyaha", "informant_name"],
           ["Diiwaangelinta No.", "registration_no"]],
          "GAR-DC", ["date_of_death", "dob"], apply=False),
    _type("Business Licence", "Shatiga Ganacsiga", "Business Licence",
          {"owner_name": _f("Owner's full name"), "business_type": _f("Type of business"),
           "address": _f("Business address"), "district": _f("Neighbourhood / district")},
          [["Magaca Ganacsiga", "@name"], ["Milkiilaha", "owner_name"], ["Nooca Ganacsiga", "business_type"],
           ["Cinwaanka", "address"], ["Xaafadda", "district"], ["Shatiga No.", "registration_no"],
           ["Dhacaya", "@expires"]],
          "GAR-BL", ["owner_name", "address"], validity=365),
    _type("Building Permit", "Ogolaanshaha Dhismaha", "Building Permit",
          {"plot_no": _f("Plot number"), "location": _f("Location / neighbourhood"),
           "building_type": _f("Type of building"), "floors": _f("Number of floors", required=False)},
          [["Codsadaha", "@name"], ["Lambarka Dhulka", "plot_no"], ["Goobta", "location"],
           ["Nooca Dhismaha", "building_type"], ["Dabaqyada", "floors"], ["Ogolaanshaha No.", "registration_no"],
           ["Dhacaya", "@expires"]],
          "GAR-BP", ["plot_no", "location"], validity=365),
    _type("Market Stall Permit", "Ogolaanshaha Suuqa", "Market Stall Permit",
          {"market_name": _f("Market"), "stall_no": _f("Stall number"), "goods": _f("Goods sold")},
          [["Magaca Ganacsadaha", "@name"], ["Suuqa", "market_name"], ["Lambarka Dukaanka", "stall_no"],
           ["Badeecada", "goods"], ["Ogolaanshaha No.", "registration_no"], ["Dhacaya", "@expires"]],
          "GAR-MS", ["market_name", "stall_no"], validity=365),
    _type("Residency Letter", "Warqadda Degenaanshaha", "Residency Letter",
          {"dob": _f("Date of birth", "date", required=False), "neighbourhood": _f("Neighbourhood"),
           "address": _f("Address", required=False), "purpose": _f("Purpose of the letter", required=False)},
          [["Magaca Buuxa", "@name"], ["Taariikhda Dhalashada", "dob"], ["Xaafadda", "neighbourhood"],
           ["Cinwaanka", "address"], ["Ujeeddada", "purpose"], ["Warqadda No.", "registration_no"],
           ["Dhacaya", "@expires"]],
          "GAR-RL", ["dob", "neighbourhood"], validity=90),
    _type("Certificate of No Objection", "Warqadda Ogolaanshaha", "Certificate of No Objection",
          {"purpose": _f("Purpose (what the person is allowed to do)"),
           "addressed_to": _f("Addressed to (office or organisation)", required=False),
           "details": _f("Details / notes", required=False)},
          [["Magaca", "@name"], ["Ujeedada", "purpose"], ["Loo Qoray", "addressed_to"],
           ["Faahfaahin", "details"], ["Warqadda No.", "registration_no"], ["Dhacaya", "@expires"]],
          "GAR-NO", ["purpose"], validity=90),
    _type("Resident ID Card", "Kaarka Degenaanshaha", "Resident ID Card",
          {"dob": _f("Date of birth", "date"), "place_of_birth": _f("Place of birth"),
           "sex": _f("Sex (Lab or Dheddig)"), "district": _f("Neighbourhood / district")},
          [], "GAR-ID", ["dob"], validity=1825, apply=False, layout="card",
          extra={"card_style": "band", "title_text": "Garowe Local Government",
                 "subtitle_text": "Resident ID Card / Kaarka Degenaanshaha",
                 "front_fields": "registration_no,dob,district", "show_dates": True, "show_logo": True}),
]


AWQAAF_TYPES = [
    _type("Marriage Certificate", "Shahaadada Guurka", "Marriage Certificate",
          {"bride_name": _f("Name of the wife, Magaca Marwada"), "marriage_date": _f("Date of marriage", "date"),
           "place_of_marriage": _f("Place of marriage"),
           "groom_birth_no": _f("Husband's birth certificate No. (links the records)", required=False),
           "bride_birth_no": _f("Wife's birth certificate No. (links the records)", required=False), "witness_1": _f("Witness 1", required=False),
           "witness_2": _f("Witness 2", required=False)},
          [["Magaca Mudanaha", "@name"], ["Magaca Marwada", "bride_name"], ["Taariikhda Guurka", "marriage_date"],
           ["Goobta Guurka", "place_of_marriage"], ["Marqaatiga 1", "witness_1"], ["Marqaatiga 2", "witness_2"],
           ["Diiwaangelinta No.", "registration_no"]],
          "AWQ-MC", ["bride_name", "marriage_date"], header=HEADER_AWQAAF, apply=False),
    _type("Divorce Certificate", "Shahaadada Furriinka", "Divorce Certificate",
          {"wife_name": _f("Name of the wife, Magaca Naagta"), "divorce_date": _f("Date of divorce", "date"),
           "place_of_divorce": _f("Place of divorce"),
           "marriage_certificate_no": _f("Marriage certificate No. (reference)", required=False),
           "witness_1": _f("Witness 1", required=False), "witness_2": _f("Witness 2", required=False)},
          [["Magaca Ninka", "@name"], ["Magaca Naagta", "wife_name"], ["Taariikhda Furriinka", "divorce_date"],
           ["Goobta Furriinka", "place_of_divorce"], ["Shahaadada Guurka No.", "marriage_certificate_no"],
           ["Marqaatiga 1", "witness_1"], ["Marqaatiga 2", "witness_2"], ["Diiwaangelinta No.", "registration_no"]],
          "AWQ-DV", ["wife_name", "divorce_date"], header=HEADER_AWQAAF, apply=False),
]


class Command(BaseCommand):
    help = "Create Garowe Local Government and its document types (idempotent)."

    def add_arguments(self, parser):
        parser.add_argument("--ministry", choices=[SLUG, AWQAAF_SLUG], default=SLUG,
                            help="Which ministry the --issuer/--approver/--admin users are added to")
        for role in ("issuer", "approver", "admin"):
            parser.add_argument(f"--{role}", action="append", default=[],
                                help=f"Existing username to add as {role} (repeatable)")

    def handle(self, *args, **opts):
        garowe = self._ministry(
            SLUG, "Garowe Local Government", "Duqa Degmada Garowe / Mayor of Garowe", TYPES, logo=True)
        awqaaf = self._ministry(
            AWQAAF_SLUG, "Ministry of Endowments and Religious Affairs",
            "Wasiirka Awqaafta iyo Arrimaha Diinta / Minister of Endowments and Religious Affairs", AWQAAF_TYPES)

        # Marriage certificates moved from Garowe to the Ministry of Endowments: remove the unused old type
        old = DocumentType.objects.filter(ministry=garowe, name="Marriage Certificate").first()
        if old is not None and not Document.objects.filter(doc_type=old).exists():
            old.delete()
            self.stdout.write("Removed unused Marriage Certificate type from Garowe")

        ministry = {SLUG: garowe, AWQAAF_SLUG: awqaaf}[opts["ministry"]]
        User = get_user_model()
        for role in ("issuer", "approver", "admin"):
            for username in opts[role]:
                user = User.objects.filter(username=username).first()
                if user is None:
                    self.stderr.write(f"  user '{username}' does not exist, skipped")
                    continue
                Membership.objects.get_or_create(user=user, ministry=ministry, role=role)
                self.stdout.write(f"  {username} -> {role}")
        self.stdout.write("Garowe Local Government and the Ministry of Endowments are ready.")

    def _ministry(self, slug, name, signatory, types, logo=False):
        ministry, created = Ministry.objects.get_or_create(slug=slug, defaults=dict(
            name=name, primary_color="#1f4fb5", signatory_title=signatory))
        if created:
            self.stdout.write(f"Created ministry: {name}")
        elif ministry.signatory_title == OLD_SIGNATORY:  # still the untouched first-version default
            ministry.signatory_title = signatory
            ministry.save(update_fields=["signatory_title"])
            self.stdout.write("Updated signatory title")
        if logo and not ministry.logo and LOGO.exists():
            ministry.logo.save("garowe-logo.png", ContentFile(LOGO.read_bytes()), save=True)
            self.stdout.write("Saved Garowe logo")
        for spec in types:
            defaults = {k: v for k, v in spec.items() if k != "name"}
            dt, made = DocumentType.objects.get_or_create(ministry=ministry, name=spec["name"], defaults=defaults)
            if made:
                self.stdout.write(f"Created document type: {name}: {spec['name']}")
            elif (dt.layout_config or {}).get("seed_version", 1) < spec["layout_config"]["seed_version"]:
                old_version = (dt.layout_config or {}).get("seed_version", 1)
                if old_version < 3:  # very first versions: new seed values win
                    dt.layout_config = {**(dt.layout_config or {}), **spec["layout_config"]}
                    dt.fields_schema = {**(dt.fields_schema or {}), **spec["fields_schema"]}
                else:  # later: only ADD what is new; anything staff changed stays as they set it
                    dt.layout_config = {**spec["layout_config"], **(dt.layout_config or {}),
                                        "seed_version": spec["layout_config"]["seed_version"]}
                    dt.fields_schema = {**spec["fields_schema"], **(dt.fields_schema or {})}
                dt.save(update_fields=["layout_config", "fields_schema"])
                self.stdout.write(f"Upgraded document type: {spec['name']}")
        return ministry
