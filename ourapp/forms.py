from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.contrib.auth.models import User, Group


class LawyerSignUpForm(UserCreationForm):
    """
    Signup form for lawyers only.
    Collects first/last name, username, password + confirmation.
    """

    first_name = forms.CharField(
        max_length=150,
        required=True,
        widget=forms.TextInput(attrs={"placeholder": "First name"}),
        label="First name",
    )
    last_name = forms.CharField(
        max_length=150,
        required=True,
        widget=forms.TextInput(attrs={"placeholder": "Last name"}),
        label="Last name",
    )

    class Meta:
        model = User
        fields = ("first_name", "last_name", "username", "password1", "password2")
        widgets = {
            "username": forms.TextInput(attrs={"placeholder": "Username"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            # ensure consistent styling on all inputs
            field.widget.attrs.setdefault("class", "cb-input")

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        username_lower = username.lower()
        if User.objects.filter(username__iexact=username_lower).exists():
            raise forms.ValidationError("Username is already taken.")
        return username_lower

    def save(self, commit=True):
        user = super().save(commit=False)
        user.username = self.cleaned_data["username"]
        user.first_name = self.cleaned_data["first_name"]
        user.last_name = self.cleaned_data["last_name"]
        if commit:
            user.save()
            group, _ = Group.objects.get_or_create(name="lawyers")
            user.groups.add(group)
        return user


class LoginForm(AuthenticationForm):
    """
    Authentication form with our default input styling.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            field.widget.attrs.setdefault("class", "cb-input")
        self.fields["username"].widget.attrs.setdefault("placeholder", "Username")
        self.fields["password"].widget.attrs.setdefault("placeholder", "Password")

