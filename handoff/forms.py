from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm

from .models import Account, Membership, Workspace


class LocalAuthenticationForm(AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].widget.attrs.pop("autofocus", None)


class LocalUserForm(UserCreationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].widget.attrs.pop("autofocus", None)

    class Meta(UserCreationForm.Meta):
        model = get_user_model()
        fields = ["username"]

    def clean_username(self):
        name = super().clean_username()
        if name.casefold().startswith("demo."):
            raise forms.ValidationError("Choose a username outside the reserved demo.* namespace.")
        return name


class WorkspaceForm(forms.ModelForm):
    class Meta:
        model = Workspace
        fields = ["name"]
        labels = {"name": "Workspace name"}


class AccountForm(forms.ModelForm):
    class Meta:
        model = Account
        fields = ["name"]
        labels = {"name": "Customer account name"}

    def __init__(self, *args, workspace, **kwargs):
        super().__init__(*args, **kwargs)
        self.workspace = workspace

    def clean_name(self):
        name = self.cleaned_data["name"]
        if self.workspace.accounts.filter(name=name).exists():
            raise forms.ValidationError("This customer account already exists.")
        return name


class MembershipForm(forms.Form):
    username = forms.CharField(max_length=150, help_text="Use the username they registered on this installation.")
    role = forms.ChoiceField(choices=Membership.Role.choices)
    account = forms.ModelChoiceField(queryset=Account.objects.none(), required=False,
                                     label="Customer account", help_text="Required for customer roles.")
    is_admin = forms.BooleanField(required=False, label="Workspace administrator",
                                  help_text="Can manage people and customer accounts.")

    def __init__(self, *args, workspace, member=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.workspace = workspace
        self.member = member
        self.fields["account"].queryset = workspace.accounts.all()
        if member:
            self.initial.update(username=member.user.username, role=member.role,
                                account=member.account_id, is_admin=member.is_admin)
            self.fields["username"].disabled = True

    def clean_username(self):
        name = self.cleaned_data["username"]
        user = get_user_model().objects.filter(username=name, is_active=True).first()
        if not user:
            raise forms.ValidationError("Ask this person to create a local account, then enter their username.")
        if not self.member and self.workspace.memberships.filter(user=user).exists():
            raise forms.ValidationError("This user is already a member. Use Edit beside their name.")
        self.selected_user = user
        return name

    def clean(self):
        data = super().clean()
        guest = data.get("role") in (Membership.Role.CUSTOMER, Membership.Role.VIEWER)
        if guest and not data.get("account"):
            self.add_error("account", "Choose the customer account for this person.")
        if not guest and data.get("account"):
            self.add_error("account", "Clear the customer account for an internal team role.")
        if guest and data.get("is_admin"):
            self.add_error("is_admin", "Only an internal team member can administer a workspace.")
        if self.member and self.member.is_admin and not data.get("is_admin"):
            if not self.workspace.memberships.filter(is_admin=True).exclude(pk=self.member.pk).exists():
                self.add_error("is_admin", "Assign another administrator before removing this role.")
        return data

    def save(self):
        membership = self.member or Membership(workspace=self.workspace, user=self.selected_user)
        for key in ("role", "account", "is_admin"):
            setattr(membership, key, self.cleaned_data[key])
        membership.save()
        return membership
