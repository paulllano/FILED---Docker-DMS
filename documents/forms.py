"""
Plain (non-model) forms: they only collect and clean user input.
Saving is done by the service layer, so forms never write to the database.
"""
from django import forms

from .services import ALLOWED_EXTENSIONS


class DocumentForm(forms.Form):
    title = forms.CharField(max_length=200)
    description = forms.CharField(widget=forms.Textarea(attrs={"rows": 4}), required=False)
    category = forms.TypedChoiceField(coerce=int, empty_value=None, required=False)
    file = forms.FileField()
    allow_duplicate = forms.BooleanField(required=False)  # "File it anyway" after a duplicate warning

    def __init__(self, *args, categories=(), file_required: bool = True, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].choices = [("", "Unfiled")] + [(c.id, c.name) for c in categories]
        self.fields["file"].required = file_required
        self.fields["file"].widget.attrs.update(accept=",".join(sorted(ALLOWED_EXTENSIONS)), **{"class": "sr-only"})
        self.fields["title"].widget.attrs.update(placeholder="e.g. Q4 Financial Report", autocomplete="off")
        self.fields["description"].widget.attrs["placeholder"] = "What is this document about? (optional)"
        for name in ("title", "description", "category"):
            self.fields[name].widget.attrs["class"] = "input"


class CategoryForm(forms.Form):
    name = forms.CharField(max_length=100)
    description = forms.CharField(max_length=255, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["name"].widget.attrs.update({"class": "input", "placeholder": "e.g. Invoices", "autocomplete": "off"})
        self.fields["description"].widget.attrs.update({"class": "input", "placeholder": "Short description (optional)"})
