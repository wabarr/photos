from django import forms

from .models import Album, Role


class AlbumForm(forms.ModelForm):
    class Meta:
        model = Album
        fields = ["name", "description"]
        widgets = {"description": forms.Textarea(attrs={"rows": 2})}


class MemberForm(forms.Form):
    user = forms.CharField(label="Username or email", max_length=254)
    role = forms.ChoiceField(choices=[(Role.VIEWER, "Viewer"), (Role.CONTRIBUTOR, "Contributor")])
