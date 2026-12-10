from django import forms

from portal.forms import DocumentForm

# Fields only staff fill in: never asked of the public.
STAFF_ONLY = ("registration_no", "receipt_no", "fee_paid", "payment_method", "payment_ref", "birth_certificate_no", "groom_birth_no", "bride_birth_no")


class PublicApplyForm(DocumentForm):
    """Application from the public: the document type's own fields, minus staff-only ones, plus a phone number."""
    website = forms.CharField(required=False, label="Leave this empty")  # honeypot for bots

    def __init__(self, doc_type, *args, **kwargs):
        super().__init__(doc_type, *args, **kwargs)
        del self.fields["photo"]
        for key in STAFF_ONLY:
            self.fields.pop(f"x_{key}", None)
        self.extra_keys = [k for k in self.extra_keys if k not in STAFF_ONLY]
        phone = self.fields.get("x_contact_phone")
        if phone is not None:
            phone.required = True
            phone.label = "Phone number with country code, e.g. +252... (Lambarka taleefanka)"
        self.fields["holder_name"].label = "Full name (Magaca oo dhan)"

    def clean_website(self):
        if self.cleaned_data.get("website"):
            raise forms.ValidationError("Invalid.")
        return ""
