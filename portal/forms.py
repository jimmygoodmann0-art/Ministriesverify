from django import forms

from documents.imaging import normalize_photo


def _field_for(kind, label, required):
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
        for key, spec in (doc_type.fields_schema or {}).items():
            if isinstance(spec, dict):
                kind, label, required = spec.get("type", "text"), spec.get("label"), spec.get("required", True)
            else:
                kind, label, required = spec, None, True
            self.fields[f"x_{key}"] = _field_for(kind, label or key.replace("_", " ").title(), required)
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
    org_color = forms.BooleanField(required=False, label="Use the organisation's own colour")
    accent_color = forms.CharField(required=False, max_length=7, label="Accent colour",
                                   widget=forms.TextInput(attrs={"type": "color"}))
    show_logo = forms.BooleanField(required=False, label="Show ministry logo")
    title_text = forms.CharField(required=False, max_length=60, label="Heading",
                                 help_text="Leave empty for the ministry name.")
    subtitle_text = forms.CharField(required=False, max_length=50, label="Document title",
                                    help_text="Leave empty for the document type name.")
    footer_text = forms.CharField(required=False, max_length=140, label="Footer line",
                                  help_text="Leave empty for the standard verification notice.")
    # ID card only
    card_style = forms.ChoiceField(required=False, label="Card style",
                                   choices=[("band", "Coloured header band"), ("line", "Thin line, white header")])
    front_fields = forms.MultipleChoiceField(
        required=False, label="Fields on the front", widget=forms.CheckboxSelectMultiple,
        help_text="Printed in this order; use the arrows to move one. The card has room for five. "
                  "If none is ticked, the first four are printed.")
    show_dates = forms.BooleanField(required=False, label="Show issue and expiry dates")
    back_text = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 3}), max_length=300,
                                label="Text on the back next to the QR", help_text="Leave empty for the standard instructions.")
    # Letter only
    letter_subtitle = forms.CharField(required=False, max_length=80, label="Line under the ministry name")
    show_photo = forms.BooleanField(required=False, label="Show holder photo")
    cert_photo = forms.BooleanField(required=False, label="Print the holder photo on the certificate",
                                    help_text="Certificate style only. Uses the photo uploaded with the document.")
    signature_label = forms.CharField(required=False, max_length=50, label="Title under the signature")
    font_size = forms.IntegerField(required=False, min_value=9, max_value=14, label="Text size (9 to 14)")
    qr_side = forms.ChoiceField(required=False, label="QR position",
                                choices=[("right", "Bottom right"), ("left", "Bottom left")])
    public_hide = forms.MultipleChoiceField(
        required=False, label="Hide on the public verification page", widget=forms.CheckboxSelectMultiple,
        help_text="Tick what the public should not see. The certificate itself is not changed, "
                  "and the holder's name is always shown.")

    background = forms.ImageField(
        required=False, label="Import background image (PNG or JPG, up to 5 MB)",
        widget=forms.FileInput(attrs={"accept": "image/png,image/jpeg"}),
        help_text="Card front: 1011 x 638 px. A4 letter: 2480 x 3508 px. "
                  "It replaces the built-in header and decoration.")
    remove_background = forms.BooleanField(required=False, label="Remove the imported background")

    CARD_ONLY = ("card_style", "front_fields", "show_dates", "back_text")
    LETTER_ONLY = ("letter_subtitle", "show_photo", "signature_label", "font_size", "qr_side", "public_hide", "cert_photo")

    def __init__(self, doc_type, *args, **kwargs):
        super().__init__(*args, **kwargs)
        drop = self.LETTER_ONLY if doc_type.layout == "card" else self.CARD_ONLY
        for name in drop:
            del self.fields[name]
        from documents.render import cfg
        current = cfg(doc_type)
        for name, field in self.fields.items():
            field.initial = current.get(name)
        self.fields["org_color"].initial = not current.get("accent_color")
        self.fields["accent_color"].initial = current.get("accent_color") or doc_type.ministry.primary_color
        if "front_fields" in self.fields:
            chosen = [k.strip() for k in (current.get("front_fields") or "").split(",") if k.strip()]
            self._offer("front_fields", doc_type, chosen, chosen_first=True)
        if "public_hide" in self.fields:
            self._offer("public_hide", doc_type, list(current.get("public_hide") or []))
            if current.get("style") != "certificate":
                del self.fields["public_hide"]  # only meaningful for certificate-style documents
                del self.fields["cert_photo"]

    def _offer(self, name, doc_type, chosen, chosen_first=False):
        """Tick boxes for the document type's fields, plus any already chosen that are no longer in its form."""
        from documents.labels import field_label
        keys = list(doc_type.fields_schema or {})
        keys += [k for k in chosen if k not in keys]
        if chosen_first:
            keys = chosen + [k for k in keys if k not in chosen]
        self.fields[name].choices = [(k, field_label(doc_type, k)) for k in keys]
        self.fields[name].initial = chosen

    def clean_front_fields(self):
        keys = self.cleaned_data.get("front_fields") or []  # in the order the page sent them
        if len(keys) > 5:
            raise forms.ValidationError("The card has room for five fields. Untick some.")
        return ",".join(keys)

    def clean_accent_color(self):
        if self.cleaned_data.get("org_color"):  # declared first, so already cleaned
            return ""
        value = self.cleaned_data.get("accent_color", "").strip()
        if value and not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise forms.ValidationError("Use a hex colour like #0b5d3b.")
        return value

    def clean_background(self):
        f = self.cleaned_data.get("background")
        if f and f.size > 5 * 1024 * 1024:
            raise forms.ValidationError("The image must be 5 MB or smaller.")
        return f

    def config(self):
        skip = ("background", "remove_background", "org_color")
        return {k: v for k, v in self.cleaned_data.items() if k not in skip and v not in ("", None)}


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
