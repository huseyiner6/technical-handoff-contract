from django import forms

from .access import can_assign_team, can_edit_draft
from .models import Handoff, Membership, Source, SourceRevision


class MemberChoices:
    def label_from_instance(self, member):
        name = member.user.get_full_name()
        identity = f"{name} ({member.user.username})" if name else member.user.username
        return f"{identity} · {member.account.name}" if member.account else identity


class MemberChoice(MemberChoices, forms.ModelChoiceField):
    pass


class MemberMultipleChoice(MemberChoices, forms.ModelMultipleChoiceField):
    pass


class HandoffForm(forms.ModelForm):
    expected_revision = forms.IntegerField(min_value=1, widget=forms.HiddenInput, required=False)

    class Meta:
        model = Handoff
        fields = ("opportunity", "account", "crm_reference", "crm_context", "signature_date", "owner", "lead",
                  "customer_contact", "customer_reviewer", "contributors", "viewers")
        field_classes = {**dict.fromkeys(("owner", "lead", "customer_reviewer"), MemberChoice),
                         **dict.fromkeys(("contributors", "viewers"), MemberMultipleChoice)}
        labels = {"account": "Customer account", "opportunity": "Opportunity name", "owner": "Handoff owner",
                  "lead": "Implementation lead", "customer_reviewer": "Customer technical reviewer",
                  "crm_reference": "CRM link or external ID", "crm_context": "CRM context",
                  "contributors": "Additional internal team", "viewers": "Customer viewers"}
        widgets = {"signature_date": forms.DateInput(attrs={"type": "date"}), "crm_context": forms.Textarea(attrs={"rows": 3}),
                   "contributors": forms.CheckboxSelectMultiple, "viewers": forms.CheckboxSelectMultiple}

    def __init__(self, *args, member, **kwargs):
        super().__init__(*args, **kwargs)
        self.member = member
        self.fields["account"].queryset = member.workspace.accounts.all()
        members = member.workspace.memberships.select_related("user", "account").filter(user__is_active=True)
        for field, role in (("owner", "engineer"), ("lead", "lead"), ("customer_reviewer", "customer"), ("viewers", "viewer")):
            self.fields[field].queryset = members.filter(role=role)
        self.fields["contributors"].queryset = members.exclude(role__in=["customer", "viewer"])
        if self.instance.pk:
            self.initial["expected_revision"] = self.instance.revision
            self.fields["expected_revision"].required = True
            if not can_assign_team(member, self.instance):
                for field in ("account", "owner", "lead", "customer_reviewer", "contributors", "viewers"):
                    del self.fields[field]
        else:
            self.initial["owner"] = member.pk
            del self.fields["expected_revision"]
        if self.instance.pk and not can_edit_draft(member, self.instance):
            for field in ("opportunity", "crm_reference", "crm_context", "signature_date", "customer_contact"):
                del self.fields[field]
        if self.instance.current_version_id and "account" in self.fields:
            self.fields["account"].disabled = True
        if "owner" in self.fields and not member.is_admin:
            self.fields["owner"].disabled = True

    def clean(self):
        data = super().clean()
        account = data.get("account")
        reviewer = data.get("customer_reviewer")
        if reviewer and reviewer.account != account:
            self.add_error("customer_reviewer", "Choose a reviewer from the selected customer account.")
        viewers = data.get("viewers")
        if viewers and viewers.exclude(account=account).exists():
            self.add_error("viewers", "Choose viewers from the selected customer account.")
        return data


def editable_deal_fields(member, handoff):
    if not handoff.draft_open:
        return set()
    form = HandoffForm(instance=handoff, member=member)
    return {field.name for field in form.visible_fields() if not field.field.disabled}


class EvidenceForm(forms.ModelForm):
    expected_revision = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    category = forms.ChoiceField(choices=[("", "Choose a source type"), *Source.Category.choices], label="Source type")
    field_order = ("category", "title", "origin", "source_version", "external_url", "locator", "kind", "private_excerpt",
                   "criterion", "expected", "observed", "result", "published_excerpt", "expected_revision")

    class Meta:
        model = SourceRevision
        fields = ("title", "origin", "source_version", "locator", "external_url", "kind", "private_excerpt",
                  "published_excerpt", "criterion", "expected", "observed", "result")
        labels = {"title": "Artifact title", "origin": "Source system or originator", "source_version": "Source version or date",
                  "external_url": "External source link", "kind": "Capture type", "criterion": "POC criterion",
                  "expected": "Expected result", "observed": "Observed result", "result": "POC result status",
                  "private_excerpt": "Private captured excerpt or observation", "published_excerpt": "Customer-shareable excerpt"}
        help_texts = {"locator": "Identify the exact call timestamp, page and clause, worksheet row, figure, or record field.",
                      "published_excerpt": "Only wording explicitly entered here may be included in the customer agreement."}
        widgets = {name: forms.Textarea(attrs={"rows": rows}) for name, rows in [
            ("private_excerpt", 4), ("published_excerpt", 3), ("criterion", 2), ("expected", 2), ("observed", 2)
        ]}

    def __init__(self, *args, member, handoff, source=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial["expected_revision"] = handoff.revision
        if source:
            current = source.revisions.first()
            self.fields["category"].disabled = True
            self.initial.update(category=source.category, title=current.title, origin=current.origin,
                                external_url=current.external_url, locator=current.locator, kind=current.kind)
        if member.role != Membership.Role.ENGINEER:
            del self.fields["published_excerpt"]

    def clean_external_url(self):
        url = self.cleaned_data["external_url"]
        if url and not url.lower().startswith(("http://", "https://")):
            raise forms.ValidationError("Enter an HTTP or HTTPS link.")
        return url

    def clean(self):
        data = super().clean()
        poc = data.get("category") == Source.Category.POC
        for field in ("criterion", "expected", "observed", "result"):
            if poc and not data.get(field):
                self.add_error(field, "Required for POC evidence.")
            elif not poc:
                data[field] = ""
        return data
