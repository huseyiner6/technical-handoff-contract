"""Completeness checks used by both the draft editor and candidate submission."""
from dataclasses import dataclass, replace

from django.urls import reverse

from .deal_forms import editable_deal_fields
from .models import Membership, Requirement, ScopeNote, Source, SourceRevision


@dataclass(frozen=True)
class Blocker:
    item_id: str
    reason: str
    fix_url: str


def blockers_for_member(member, handoff, blockers):
    """Leave an assignment blocker readable when the linked input is unavailable."""
    edit_url = reverse("handoff_edit", args=[member.workspace_id, handoff.pk]) + "#id_"
    fields = editable_deal_fields(member, handoff)
    return [replace(blocker, fix_url="") if blocker.fix_url.startswith(edit_url)
            and blocker.fix_url.removeprefix(edit_url) not in fields else blocker for blocker in blockers]


def material_conflict_blocker(conflict):
    if not conflict.material:
        return None
    req = conflict.requirement
    if not (conflict.resolution.strip() and conflict.parties.strip() and conflict.resolved_on and conflict.basis_id):
        reason = f"Resolve the material conflict on {req.item_id} with the responsible parties and dated evidence."
        field = "resolution"
    elif conflict.commercial and conflict.basis.source.category != Source.Category.CLARIFICATION:
        reason = "Link the responsible parties’ commercial clarification."
        field = "basis"
    else:
        return None
    url = reverse("scope_edit", args=[req.handoff.workspace_id, req.handoff_id, "conflict", conflict.pk])
    return Blocker(conflict.item_id, reason, f"{url}#id_{field}")


def validate_draft(handoff):
    """Return all actionable blockers. The caller controls transaction and authorization."""
    blockers = []
    root = [handoff.workspace_id, handoff.pk]

    def block(item, reason, route, *args, field=""):
        url = reverse(route, args=[*root, *args])
        blockers.append(Blocker(item, reason, f"{url}#id_{field}" if field else url))

    def valid_owner(owner):
        return (owner and owner.workspace_id == handoff.workspace_id and owner.user.is_active
                and (not owner.is_guest or owner.account_id == handoff.account_id))

    deal_id = f"H-{handoff.pk}"
    missing = dict(handoff.missing_details())
    for field, role, label in (("owner", Membership.Role.ENGINEER, "Handoff owner"),
                               ("lead", Membership.Role.LEAD, "Implementation lead"),
                               ("customer_reviewer", Membership.Role.CUSTOMER, "Customer technical reviewer")):
        member = getattr(handoff, field)
        if not valid_owner(member) or member.role != role:
            missing[field] = label
    for field, label in missing.items():
        block(deal_id, f"Complete {label.lower()}.", "handoff_edit", field=field)
    if not handoff.outcome.strip():
        block(f"O-{handoff.pk}", "Define the promised customer outcome.", "scope_plan", field="outcome")
    if not handoff.go_live.strip():
        block(f"GL-{handoff.pk}", "Enter the customer-visible go-live definition.", "scope_plan", field="go_live")

    requirements = list(handoff.requirements.select_related("owner__user").prefetch_related(
        "evidence", "criteria__owner__user", "notes__owner__user", "conflicts__basis__source"))
    if not requirements:
        block(deal_id, "Add a requirement for the promised outcome.", "requirement_add", field="title")
    for req in requirements:
        def item_block(reason, field):
            block(req.item_id, reason, "scope_edit", "requirement", req.pk, field=field)

        if req.decision == Requirement.Decision.UNRESOLVED:
            item_block("Decide whether this requirement is in scope.", "decision")
        if not valid_owner(req.owner):
            item_block("Assign an accountable owner.", "owner")
        if not req.rationale.strip():
            item_block("Explain the scope decision in the customer-visible rationale.", "rationale")
        if not req.evidence.all():
            item_block("Link a source revision or a captured clarification.", "supports")
        criteria = req.criteria.all()
        if req.decision == Requirement.Decision.IN and not criteria:
            block(req.item_id, "Add a measurable acceptance criterion.", "scope_add", req.pk, "criterion", field="title")
        for criterion in criteria:
            if req.decision != Requirement.Decision.IN:
                continue
            for field, reason in (("conditions", "State the operating conditions."), ("procedure", "Describe the verification procedure."),
                                  ("pass_rule", "Define the observable pass condition."), ("owner", "Assign a verification owner.")):
                complete = valid_owner(criterion.owner) if field == "owner" else getattr(criterion, field).strip()
                if not complete:
                    block(criterion.item_id, reason, "scope_edit", "criterion", criterion.pk, field=field)
        for note in req.notes.all():
            if note.status == ScopeNote.Status.COMPLETE:
                continue
            if note.status != ScopeNote.Status.OPEN and note.kind not in (ScopeNote.Kind.DEPENDENCY, ScopeNote.Kind.OBLIGATION):
                continue
            fields = [("owner", "Assign an owner."), ("action", "Record the next action."), ("due_point", "Set a due date or triggering milestone.")]
            if note.kind == ScopeNote.Kind.DEPENDENCY:
                fields.append(("consequence", "Describe the consequence of this dependency."))
            for field, reason in fields:
                complete = valid_owner(note.owner) if field == "owner" else getattr(note, field).strip()
                if not complete:
                    block(note.item_id, reason, "scope_edit", "note", note.pk, field=field)
        for conflict in req.conflicts.all():
            blocker = material_conflict_blocker(conflict)
            if blocker:
                blockers.append(blocker)

    in_scope_criteria = handoff.criteria.filter(requirement__decision=Requirement.Decision.IN)
    linked_criteria = handoff.go_live_criteria.all()
    if in_scope_criteria.exists() and not linked_criteria.filter(pk__in=in_scope_criteria).exists():
        block(f"GL-{handoff.pk}", "Select the applicable acceptance criteria for go-live.", "scope_plan", field="go_live_criteria_0")
    if linked_criteria.exclude(pk__in=in_scope_criteria).exists():
        block(f"GL-{handoff.pk}", "Update go-live references to reflect current scope decisions.", "scope_plan", field="go_live")
    if handoff.go_live_dependencies.exclude(kind=ScopeNote.Kind.DEPENDENCY).exists():
        block(f"GL-{handoff.pk}", "Update the go-live dependency references.", "scope_plan", field="go_live")

    pocs = SourceRevision.objects.filter(source__handoff=handoff, source__category=Source.Category.POC).select_related(
        "disposition__criterion__requirement")
    for rev in pocs:
        disp = getattr(rev, "disposition", None)
        item = f"POC-{rev.pk}"
        if not disp or bool(disp.criterion_id) == bool(disp.exclusion.strip()):
            block(item, "Map this POC to an acceptance criterion or explain its exclusion.", "poc_edit", rev.pk, field="criterion")
        elif disp.criterion_id and disp.criterion.requirement.decision != Requirement.Decision.IN:
            block(item, "Map this POC to a criterion for an in-scope requirement or explain its exclusion.", "poc_edit", rev.pk, field="criterion")
        elif disp.criterion_id and rev.result in (SourceRevision.Result.PARTIAL, SourceRevision.Result.FAILED) and not disp.limitation.strip():
            block(item, "Describe the POC limitation and its delivery disposition.", "poc_edit", rev.pk, field="limitation")
    return blockers
