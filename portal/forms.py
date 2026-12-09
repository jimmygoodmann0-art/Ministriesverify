from django import forms

from documents.imaging import normalize_photo


def _field_for(kind, label, required, choices=None):
    if kind == "choice":
        return forms.ChoiceField(label=label, required=required,
                                 choices=([("", "---------")] if not required else []) + [(c, c) for c in (choices or [])])
    if kind == "date":
        return forms.DateField(label=label, required=required,
                               widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    if kind == "number":
        return forms.IntegerField(label=label, required=required)
    if kind == "textarea":
        return forms.CharField(label=label, required=required, widget=forms.Textarea(attrs={"rows": 3}))
    return forms.CharField(label=label, required=required, max_length=200)


class DocumentForm(forms.Form):
    """Core fields plus whatever the DocumentType's fields_schema declares.

    fields_schema examples:
      {"plot_no": "text", "dob": "date"}
      {"plot_no": {"type": "text", "label": "Plot number", "required": false}}
    """
    holder_name = forms.CharField(max_length=200)
    photo = forms.ImageField(required=False)

    def __init__(self, doc_type, *args, instance=None, allow_issue_now=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.doc_type = doc_type
        if allow_issue_now:
            self.fields["issue_now"] = forms.BooleanField(
                required=False, initial=True, label="Issue immediately (super admin, no approval needed)")
        self.extra_keys = []
        for key, spec in doc_type.field_items():
            choices = None
            if isinstance(spec, dict):
                kind, label, required = spec.get("type", "text"), spec.get("label"), spec.get("required", True)
                choices = spec.get("choices")
            else:
                kind, label, required = spec, None, True
            self.fields[f"x_{key}"] = _field_for(kind, label or key.replace("_", " ").title(), required, choices)
            self.extra_keys.append(key)
        if instance is not None:
            self.fields["holder_name"].initial = instance.holder_name
            for key in self.extra_keys:
                self.fields[f"x_{key}"].initial = (instance.data or {}).get(key)

    def clean_photo(self):
        photo = self.cleaned_data.get("photo")
        if photo and photo.size > 5 * 1024 * 1024:
            raise forms.ValidationError("Photo must be under 5 MB.")
        if photo:
            try:
                return normalize_photo(photo)  # resized JPEG, metadata removed
            except Exception:
                raise forms.ValidationError("Could not read that image.")
        return photo

    def build_data(self):
        data = {}
        for key in self.extra_keys:
            value = self.cleaned_data.get(f"x_{key}")
            if value is None or value == "":
                continue
            data[key] = value.isoformat() if hasattr(value, "isoformat") else value
        return data


class RevokeForm(forms.Form):
    reason = forms.CharField(widget=forms.Textarea(attrs={"rows": 3}), max_length=500)


import re  # noqa: E402


class DesignForm(forms.Form):
    """Look of a document type's card or letter. Saved into DocumentType.layout_config."""
    accent_color = forms.CharField(required=False, max_length=7, label="Accent colour (hex)",
                                   help_text="Like #0b5d3b. Leave blank to use the ministry colour.")
    show_logo = forms.BooleanField(required=False, label="Show ministry logo")
    title_text = forms.CharField(required=False, max_length=60, label="Heading",
                                 help_text="Blank = ministry name")
    subtitle_text = forms.CharField(required=False, max_length=50, label="Document title",
                                    help_text="Blank = document type name")
    footer_text = forms.CharField(required=False, max_length=140, label="Footer line",
                                  help_text="Blank = standard verification notice")
    # ID card only
    card_style = forms.ChoiceField(required=False, label="Card style",
                                   choices=[("band", "Coloured header band"), ("line", "Thin line, white header")])
    front_fields = forms.CharField(required=False, max_length=150, label="Fields on the front (comma separated keys)",
                                   help_text="Order matters, e.g. id_number,dob. Blank = first four.")
    show_dates = forms.BooleanField(required=False, label="Show issue and expiry dates")
    back_text = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 3}), max_length=300,
                                label="Text on the back next to the QR", help_text="Blank = standard instructions")
    # Letter only
    letter_subtitle = forms.CharField(required=False, max_length=80, label="Line under the ministry name")
    show_photo = forms.BooleanField(required=False, label="Show holder photo")
    signature_label = forms.CharField(required=False, max_length=50, label="Title under the signature")
    font_size = forms.IntegerField(required=False, min_value=9, max_value=14, label="Text size (9 to 14)")
    qr_side = forms.ChoiceField(required=False, label="QR position",
                                choices=[("right", "Bottom right"), ("left", "Bottom left")])

    # Framed certificate only
    cert_head_so = forms.CharField(required=False, max_length=80, label="Heading, Somali (one or two lines)",
                                   widget=forms.Textarea(attrs={"rows": 2}))
    cert_sub_so = forms.CharField(required=False, max_length=80, label="Italic lines under the Somali heading",
                                  widget=forms.Textarea(attrs={"rows": 2}))
    cert_head_en = forms.CharField(required=False, max_length=80, label="Heading, English",
                                   widget=forms.Textarea(attrs={"rows": 2}))
    cert_sub_en = forms.CharField(required=False, max_length=80, label="Italic line under the English heading",
                                  help_text="Blank = ministry name")
    cert_title_so = forms.CharField(required=False, max_length=40, label="Title, Somali (big)")
    cert_title_en = forms.CharField(required=False, max_length=40, label="Title, English (small)")
    cert_name_label = forms.CharField(required=False, max_length=40, label="Label for the holder's name")
    cert_number_label = forms.CharField(required=False, max_length=40, label="Label for the registration number")
    cert_date_label = forms.CharField(required=False, max_length=40, label="Label for the issue date")
    cert_sig_so = forms.CharField(required=False, max_length=60, label="Signatory title, Somali")
    cert_sig_en = forms.CharField(required=False, max_length=60, label="Signatory title, English",
                                  help_text="Blank = ministry signatory title")
    cert_show_stamp = forms.BooleanField(required=False, label="Show the official stamp")
    cert_stamp_top = forms.CharField(required=False, max_length=60, label="Stamp text, top")
    cert_stamp_bottom = forms.CharField(required=False, max_length=46, label="Stamp text, bottom",
                                        help_text="Blank = ministry name")
    cert_show_watermark = forms.BooleanField(required=False, label="Faint logo in the background")
    # all layouts
    field_order = forms.CharField(required=False, max_length=200, label="Order of the document fields (comma separated keys)",
                                  help_text="e.g. birth_date,birth_place,sex. Used on forms and printouts.")

    CARD_ONLY = ("card_style", "front_fields", "show_dates", "back_text")
    LETTER_ONLY = ("letter_subtitle", "show_photo", "signature_label", "font_size", "qr_side")
    CERT_ONLY = ("cert_head_so", "cert_sub_so", "cert_head_en", "cert_sub_en", "cert_title_so", "cert_title_en",
                 "cert_name_label", "cert_number_label", "cert_date_label", "cert_sig_so", "cert_sig_en",
                 "cert_show_stamp", "cert_stamp_top", "cert_stamp_bottom", "cert_show_watermark")

    def __init__(self, doc_type, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if doc_type.layout == "card":
            drop = self.LETTER_ONLY + self.CERT_ONLY
        elif doc_type.layout == "certificate":
            drop = self.CARD_ONLY + self.LETTER_ONLY + ("title_text", "subtitle_text")
        else:
            drop = self.CARD_ONLY + self.CERT_ONLY
        for name in drop:
            del self.fields[name]
        from documents.render import cfg
        current = cfg(doc_type)
        for name, field in self.fields.items():
            value = current.get(name)
            if name == "field_order":
                value = ",".join(value or [])
            field.initial = value

    def clean_accent_color(self):
        value = self.cleaned_data.get("accent_color", "").strip()
        if value and not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise forms.ValidationError("Use a hex colour like #0b5d3b.")
        return value

    def config(self):
        out = {}
        for k, v in self.cleaned_data.items():
            if v in ("", None):
                continue
            if k == "field_order":
                v = [s.strip() for s in v.split(",") if s.strip()]
            elif isinstance(v, str):
                v = v.replace("\r\n", "\n").strip()
            out[k] = v
        return out


class LegacyForm(DocumentForm):
    """Register an existing paper document: keeps its ORIGINAL dates and gets a QR sticker."""

    def __init__(self, doc_type, *args, **kwargs):
        super().__init__(doc_type, *args, **kwargs)
        self.fields["issue_date"] = forms.DateField(
            label="Date printed on the paper (issue date)",
            widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
        self.fields["expiry_date"] = forms.DateField(
            required=False, label="Expiry date on the paper (if any)",
            widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
        self.fields["reference"] = forms.CharField(
            required=False, max_length=100, label="Number on the paper (reference)",
            help_text="Used to stop the same paper being registered twice.")
        self.fields["scan"] = forms.FileField(
            required=False, label="Scan or photo of the paper (optional, kept private)")

    def clean_scan(self):
        f = self.cleaned_data.get("scan")
        if f and f.size > 5 * 1024 * 1024:
            raise forms.ValidationError("File must be under 5 MB.")
        if f and not (f.name.lower().endswith((".pdf", ".jpg", ".jpeg", ".png"))):
            raise forms.ValidationError("Use a PDF, JPG or PNG file.")
        return f

    def clean(self):
        data = super().clean()
        i, e = data.get("issue_date"), data.get("expiry_date")
        if i and e and e < i:
            self.add_error("expiry_date", "Expiry cannot be before the issue date.")
        return data
