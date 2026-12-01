"""Compare items in the two frozen projections with stable, handoff-local keys."""
from django import forms

from .snapshots import review_items


class ChangeRequestForm(forms.Form):
    expected_revision = forms.IntegerField(widget=forms.HiddenInput, min_value=1)
    affected_ids = forms.MultipleChoiceField(label="Affected baseline items", widget=forms.CheckboxSelectMultiple)
    rationale = forms.CharField(label="Reason for the change", max_length=3000, widget=forms.Textarea(attrs={"rows": 3}),
                                help_text="Shared with the internal and customer reviewers.")
    impact = forms.CharField(label="Expected impact on scope, timing or effort", max_length=3000,
                             widget=forms.Textarea(attrs={"rows": 3}), help_text="Shared with both reviewers.")

    def __init__(self, *args, predecessor, revision, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["affected_ids"].choices = [
            (item_id, f"{item_id} · {label}") for item_id, label in review_items(predecessor.shared)
        ]
        self.initial["expected_revision"] = revision


def projected_items(shared, private):
    items = {}

    def add(item_id, kind, fields):
        items[item_id, kind] = fields

    add(f"H-{shared['handoff_id']}", "Handoff", {key: shared[key] for key in (
        "account", "opportunity", "opportunity_ref", "owner", "lead", "customer"
    )})
    add(shared["outcome_id"], "Customer outcome", {"outcome": shared["outcome"]})
    add(shared["go_live_id"], "Go-live definition", {key: shared[key] for key in (
        "go_live", "go_live_criteria", "go_live_dependencies"
    )})
    for req in shared["requirements"]:
        add(req["id"], "Requirement", {k: v for k, v in req.items() if k not in ("id", "notes", "criteria", "evidence")})
        for key, kind in (("criteria", "Acceptance criterion"), ("notes", "Scope note")):
            for row in req[key]:
                add(row["id"], kind, {"requirement": req["id"], **{k: v for k, v in row.items() if k != "id"}})
        for row in req["evidence"]:
            add(f"{req['id']} · {row['id']}", "Linked evidence", {"relation": row["relation"], "excerpt": row["excerpt"]})
    for row in shared["poc_dispositions"]:
        add(row["id"], "POC disposition", {k: v for k, v in row.items() if k != "id"})
    if private is not None:
        add(f"H-{shared['handoff_id']}", "Internal deal details",
            {k: v for k, v in private.items() if k not in ("sources", "conflicts")})
        for key, kind in (("sources", "Internal source revision"), ("conflicts", "Internal conflict")):
            for row in private[key]:
                add(row["id"], kind, {k: v for k, v in row.items() if k != "id"})
    return items


def display_value(value):
    if isinstance(value, list):
        return ", ".join(str(item) for item in value) or "None"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return str(value) if value not in (None, "") else "—"


LABELS = {"go_live": "Definition", "go_live_criteria": "Applicable criteria", "go_live_dependencies": "Dependencies",
          "conditions": "Operating conditions", "procedure": "Verification procedure", "pass_rule": "Observable pass condition",
          "viewer_ids": "Viewer membership IDs"}


def version_changes(before_shared, after_shared, *, before_private=None, after_private=None):
    before = projected_items(before_shared, before_private)
    after = projected_items(after_shared, after_private)
    stable_dependencies = {}
    for (item_id, kind), note in after.items():
        if kind == "Scope note" and note["kind"] == "Dependency" and note == before.get((item_id, kind)):
            stable_dependencies.setdefault(note["requirement"], []).append({"id": item_id, "description": note["description"]})
    changes = []
    for key in dict.fromkeys([*before, *after]):
        old, new = before.get(key, {}), after.get(key, {})
        if old == new:
            continue
        status = "Added" if key not in before else "Removed" if key not in after else "Modified"
        fields = [{"label": LABELS.get(field, field.replace("_", " ").capitalize()),
                   "old": display_value(old.get(field)), "new": display_value(new.get(field))}
                  for field in dict.fromkeys([*old, *new]) if old.get(field) != new.get(field)]
        row = {"item_id": key[0], "kind": key[1], "status": status, "fields": fields}
        if key[1] in ("Requirement", "Acceptance criterion") and old.get("owner") and old["owner"] == new.get("owner"):
            row["unchanged_owner"] = old["owner"]
        if key[1] == "Requirement":
            row["unchanged_dependencies"] = stable_dependencies.get(key[0], [])
        changes.append(row)
    return changes
