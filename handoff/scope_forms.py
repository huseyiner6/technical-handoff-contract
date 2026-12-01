from django import forms
from django.db.models import Max, Q
from django.utils import timezone

from .deal_forms import MemberChoice
from .models import Conflict, Criterion, Handoff, Membership, PocDisposition, Requirement, RequirementEvidence, ScopeNote, Source, SourceRevision


def draft_revisions(handoff):
    return SourceRevision.objects.filter(source__handoff=handoff).select_related("source").order_by("source_id", "number")


def responsible_members(handoff):
    return handoff.workspace.memberships.filter(user__is_active=True).filter(
        Q(account__isnull=True) | Q(account_id=handoff.account_id)
    ).select_related("user", "account")


class RevisionLabel:
    def label_from_instance(self, revision):
        return f"{revision.title} · rev {revision.number} · {revision.locator} (REV-{revision.pk})"


class RevisionChoice(RevisionLabel, forms.ModelChoiceField):
    pass


class RevisionMultipleChoice(RevisionLabel, forms.ModelMultipleChoiceField):
    pass


class ScopeForm(forms.ModelForm):
    expected_revision = forms.IntegerField(widget=forms.HiddenInput, min_value=1)

    def __init__(self, *args, handoff, **kwargs):
        super().__init__(*args, **kwargs)
        self.handoff = handoff
        self.initial["expected_revision"] = handoff.revision
        if "owner" in self.fields:
            self.fields["owner"].queryset = responsible_members(handoff)
        for field in self.fields.values():
            if isinstance(field.widget, forms.Textarea):
                field.widget.attrs["rows"] = 3


class PlanForm(ScopeForm):
    class Meta:
        model = Handoff
        fields = ["outcome", "go_live", "go_live_criteria", "go_live_dependencies"]
        labels = {"outcome": "Promised customer outcome", "go_live": "Customer-visible go-live definition",
                  "go_live_criteria": "Applicable acceptance criteria", "go_live_dependencies": "Applicable dependencies"}
        widgets = {"go_live_criteria": forms.CheckboxSelectMultiple, "go_live_dependencies": forms.CheckboxSelectMultiple}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["go_live_criteria"].queryset = self.handoff.criteria.filter(requirement__decision=Requirement.Decision.IN)
        self.fields["go_live_dependencies"].queryset = ScopeNote.objects.filter(
            requirement__handoff=self.handoff, kind=ScopeNote.Kind.DEPENDENCY
        ).order_by("pk")


def next_number(items, handoff, prefix, preferred=None):
    # Removed IDs stay reserved, including criteria removed with a parent requirement.
    removed = handoff.events.filter(action="scope.item.removed", item_id__startswith=prefix).values_list("item_id", flat=True)
    retired = {int(item_id.removeprefix(prefix)) for item_id in removed}
    if preferred is not None and preferred not in retired and not items.filter(number=preferred).exists():
        return preferred
    return max(items.aggregate(last=Max("number"))["last"] or 0, max(retired, default=0)) + 1


class RequirementForm(ScopeForm):
    class Meta:
        model = Requirement
        fields = ["title", "decision", "owner", "rationale"]
        labels = {"title": "Requirement", "decision": "Scope decision", "owner": "Accountable owner",
                  "rationale": "Customer-visible rationale"}
        field_classes = {"owner": MemberChoice}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for value, label in RequirementEvidence.Relation.choices:
            self.fields[value] = RevisionMultipleChoice(queryset=draft_revisions(self.handoff), required=False,
                                                       label=f"{label} this requirement")
            if self.instance.pk:
                self.initial[value] = list(self.instance.evidence.filter(relation=value).values_list("revision_id", flat=True))

    def clean(self):
        data = super().clean()
        seen = set()
        for value in RequirementEvidence.Relation.values:
            ids = {rev.pk for rev in data.get(value, [])}
            if seen & ids:
                self.add_error(value, "Choose one relationship per source revision.")
            seen.update(ids)
        if self.instance.pk:
            pairs = self.instance.conflicts.values_list("first_id", "second_id")
            if any(first not in seen or second not in seen for first, second in pairs):
                self.add_error(None, "Retain both references for each recorded conflict.")
        return data

    def save(self):
        req = super().save(commit=False)
        if not req.pk:
            req.number = next_number(self.handoff.requirements, self.handoff, "R-")
        req.save()
        selected = {}
        for relation in RequirementEvidence.Relation.values:
            selected.update({rev.pk: relation for rev in self.cleaned_data[relation]})
        req.evidence.exclude(revision_id__in=selected).delete()
        for revision_id, relation in selected.items():
            req.evidence.update_or_create(revision_id=revision_id, defaults={"relation": relation})
        return req


class CriterionForm(ScopeForm):
    class Meta:
        model = Criterion
        fields = ["title", "conditions", "procedure", "pass_rule", "owner"]
        labels = {"title": "Criterion", "conditions": "Operating conditions", "procedure": "Verification procedure",
                  "pass_rule": "Observable pass condition", "owner": "Verification owner"}
        field_classes = {"owner": MemberChoice}

    def save(self):
        criterion = super().save(commit=False)
        if not criterion.pk:
            criterion.number = next_number(self.handoff.criteria, self.handoff, "AC-", preferred=criterion.requirement.number)
        criterion.save()
        return criterion


class NoteForm(ScopeForm):
    class Meta:
        model = ScopeNote
        fields = ["kind", "description", "status", "consequence", "owner", "action", "due_point"]
        labels = {"description": "Customer-visible description", "due_point": "Due date or triggering milestone"}
        field_classes = {"owner": MemberChoice}
        help_texts = {"status": "Choose Open for work that someone still needs to do."}

    def clean(self):
        data = super().clean()
        if data.get("kind") in (ScopeNote.Kind.DEPENDENCY, ScopeNote.Kind.OBLIGATION) and data.get("status") == ScopeNote.Status.RECORDED:
            self.add_error("status", "Choose Open or Completed for a dependency or obligation.")
        return data


class ConflictForm(ScopeForm):
    class Meta:
        model = Conflict
        fields = ["first", "second", "disputed_claim", "material", "commercial", "resolution", "parties", "resolved_on", "basis"]
        labels = {"first": "First conflicting reference", "second": "Second conflicting reference",
                  "material": "Material conflict", "commercial": "Commercial term",
                  "parties": "Responsible parties", "basis": "Resolution evidence", "resolved_on": "Resolution date"}
        help_texts = {"material": "Changes the promised scope, price assumption, acceptance condition or feasibility.",
                      "commercial": "Commercial decisions need a captured clarification from the responsible parties."}
        widgets = {"resolved_on": forms.DateInput(attrs={"type": "date"})}
        field_classes = dict.fromkeys(("first", "second", "basis"), RevisionChoice)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        revisions = draft_revisions(self.handoff)
        for field in ("first", "second"):
            self.fields[field].queryset = revisions.filter(requirement_links__requirement=self.instance.requirement)
        self.fields["basis"].queryset = revisions
        if self.instance.pk:
            for field in ("first", "second", "disputed_claim", "material", "commercial"):
                self.fields[field].disabled = True
        else:
            for field in ("resolution", "parties", "resolved_on", "basis"):
                del self.fields[field]

    def clean(self):
        data = super().clean()
        if data.get("first") and data.get("first") == data.get("second"):
            self.add_error("second", "Choose two different captured revisions.")
        if not self.instance.pk:
            return data
        for field in ("resolution", "parties", "resolved_on", "basis"):
            if not data.get(field):
                self.add_error(field, "Required to record a resolution.")
        if data.get("resolved_on") and data["resolved_on"] > timezone.localdate():
            self.add_error("resolved_on", "Enter the date the parties resolved this issue.")
        if data.get("commercial") and data.get("basis") and data["basis"].source.category != Source.Category.CLARIFICATION:
            self.add_error("basis", "Select a captured clarification from the responsible parties.")
        return data


class PocForm(ScopeForm):
    class Meta:
        model = PocDisposition
        fields = ["criterion", "exclusion", "limitation"]
        labels = {"criterion": "Mapped acceptance criterion", "exclusion": "Reason for exclusion",
                  "limitation": "Observed limitation and delivery disposition"}
        help_texts = {"exclusion": "Customer-visible. Map the POC to one criterion or explain its exclusion.",
                      "limitation": "Customer-visible. For a partial or failed POC, explain the narrower promise or why the limitation excludes it."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["criterion"].queryset = self.handoff.criteria.filter(requirement__decision=Requirement.Decision.IN)

    def clean(self):
        data = super().clean()
        if bool(data.get("criterion")) == bool(data.get("exclusion")):
            self.add_error("exclusion", "Map this POC to a criterion or enter an exclusion reason. Choose one.")
        if data.get("criterion") and self.instance.revision.result in (SourceRevision.Result.PARTIAL, SourceRevision.Result.FAILED) and not data.get("limitation"):
            self.add_error("limitation", "Describe the limitation and how delivery will address it.")
        return data
