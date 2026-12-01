from collections import defaultdict

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods

from .access import can_edit_draft, draft_for, has_editor_role
from .drafts import StaleDraft, advance_draft, record_event
from .models import Conflict, Criterion, Handoff, PocDisposition, Requirement, ScopeNote, Source
from .readiness import blockers_for_member, validate_draft
from .review_views import RevisionForm, closed_draft_conflict
from .reviews import is_author
from .scope_forms import ConflictForm, CriterionForm, NoteForm, PlanForm, PocForm, RequirementForm, draft_revisions


@login_required
@require_GET
def scope_matrix(request, workspace_id, handoff_id, check=False):
    member, handoff = draft_for(request.user, workspace_id, handoff_id)
    blockers = blockers_for_member(member, handoff, validate_draft(handoff))
    grouped = defaultdict(list)
    for blocker in blockers:
        grouped[blocker.item_id].append(blocker)
    only_unresolved = request.GET.get("filter") == "unresolved"
    requirements = []
    material_conflicts = []
    for req in handoff.requirements.select_related("owner__user").prefetch_related(
            "evidence__revision__source", "criteria__owner__user", "notes__owner__user",
            "conflicts__first__source", "conflicts__second__source", "conflicts__basis__source", "conflicts__recorded_by"):
        req.blockers = grouped[req.item_id]
        details = [*req.criteria.all(), *req.notes.all(), *req.conflicts.all()]
        for detail in details:
            detail.blockers = grouped[detail.item_id]
        for issue in req.conflicts.all():
            if issue.blockers:
                relations = {link.revision_id: link.get_relation_display() for link in req.evidence.all()}
                issue.statements = [(rev, relations.get(rev.pk)) for rev in (issue.first, issue.second)]
                material_conflicts.append(issue)
        has_open_issue = any(issue for issue in req.conflicts.all() if not issue.resolved_on)
        if not only_unresolved or req.blockers or has_open_issue or any(item.blockers for item in details):
            requirements.append(req)
    pocs = list(draft_revisions(handoff).filter(source__category=Source.Category.POC).select_related("disposition__criterion"))
    for revision in pocs:
        revision.blockers = grouped[f"POC-{revision.pk}"]
    return render(request, "handoff/scope.html", {
        "member": member, "workspace": member.workspace, "handoff": handoff, "can_edit": can_edit_draft(member, handoff),
        "requirements": requirements, "material_conflicts": material_conflicts, "pocs": pocs, "blockers": blockers, "checked": check,
        "only_unresolved": only_unresolved, "can_submit": is_author(member, handoff) and handoff.draft_open,
    })


FORMS = {
    "plan": (PlanForm, "Outcome and go-live"),
    "requirement": (RequirementForm, "Requirement"),
    "criterion": (CriterionForm, "Acceptance criterion"),
    "note": (NoteForm, "Scope note or obligation"),
    "conflict": (ConflictForm, "Evidence conflict"),
    "poc": (PocForm, "POC disposition"),
}


def scope_instance(handoff, kind, item_id, requirement_id, revision_id):
    if kind == "plan":
        return handoff
    if kind == "poc":
        revision = get_object_or_404(draft_revisions(handoff), pk=revision_id, source__category=Source.Category.POC)
        return getattr(revision, "disposition", None) or PocDisposition(revision=revision)
    if kind == "requirement":
        return get_object_or_404(handoff.requirements, pk=item_id) if item_id else Requirement(handoff=handoff)
    models = {"criterion": Criterion, "note": ScopeNote, "conflict": Conflict}
    if kind not in models:
        raise Http404
    model = models[kind]
    if item_id:
        return get_object_or_404(model, pk=item_id, requirement__handoff=handoff)
    requirement = get_object_or_404(handoff.requirements, pk=requirement_id)
    if kind == "criterion":
        return Criterion(handoff=handoff, requirement=requirement)
    return model(requirement=requirement)


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def scope_form(request, workspace_id, handoff_id, kind, item_id=None, requirement_id=None, revision_id=None):
    member, handoff = draft_for(request.user, workspace_id, handoff_id)
    if not has_editor_role(member):
        raise PermissionDenied
    if not handoff.draft_open:
        return closed_draft_conflict(request, handoff)
    # Dedicated routes carry the plan and POC context. Nested routes only admit their item types.
    if kind not in FORMS or (item_id and kind in ("plan", "poc")) or (requirement_id and kind not in ("criterion", "conflict", "note")):
        raise Http404
    instance = scope_instance(handoff, kind, item_id, requirement_id, revision_id)
    form_class, title = FORMS[kind]
    form = form_class(request.POST if request.method == "POST" else None, handoff=handoff, instance=instance)
    status = 200
    if request.method == "POST" and form.is_valid():
        try:
            advance_draft(handoff, form.cleaned_data["expected_revision"])
        except StaleDraft as exc:
            form.add_error(None, str(exc))
            status = 409
        else:
            if kind == "conflict" and item_id:
                instance.recorded_by = request.user
            saved = form.save()
            stable_id = f"H-{handoff.pk}" if isinstance(saved, Handoff) else saved.item_id
            record_event(handoff, request.user, f"scope.{kind}.saved", item_id=stable_id)
            messages.success(request, f"{title} saved.")
            return redirect("scope_matrix", workspace_id=workspace_id, handoff_id=handoff.pk)
    if item_id:
        title = f"{instance.item_id} · {title}"
    return render(request, "handoff/draft_form.html", {
        "member": member, "workspace": member.workspace, "handoff": handoff, "form": form, "title": title,
        "remove_kind": kind if item_id and kind in ("requirement", "criterion", "note") else None,
        "action": "Save changes", "stale": status == 409, "scope_form": True,
        "scope_requirement": getattr(instance, "requirement", None), "poc_revision": getattr(instance, "revision", None) if kind == "poc" else None,
    }, status=status)


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def remove_scope_item(request, workspace_id, handoff_id, kind, item_id):
    member, handoff = draft_for(request.user, workspace_id, handoff_id)
    if not has_editor_role(member):
        raise PermissionDenied
    if not handoff.draft_open:
        return closed_draft_conflict(request, handoff)
    if not handoff.pending_change or kind not in ("requirement", "criterion", "note"):
        raise Http404
    item = scope_instance(handoff, kind, item_id, None, None)
    form = RevisionForm(request.POST if request.method == "POST" else None, initial={"expected_revision": handoff.revision})
    if request.method == "POST" and form.is_valid():
        try:
            advance_draft(handoff, form.cleaned_data["expected_revision"])
        except StaleDraft as exc:
            form.add_error(None, str(exc))
        else:
            if kind == "requirement":
                for criterion in item.criteria.all():
                    record_event(handoff, request.user, "scope.item.removed", item_id=criterion.item_id)
            record_event(handoff, request.user, "scope.item.removed", item_id=item.item_id)
            item.delete()
            messages.success(request, "Removed from the amendment draft. The accepted agreement retains the original item.")
            return redirect("scope_matrix", workspace_id, handoff_id)
    stale = bool(form.non_field_errors())
    return render(request, "handoff/remove_scope.html", {"member": member, "workspace": member.workspace, "handoff": handoff,
                  "item": item, "kind": kind, "form": form, "stale": stale}, status=409 if stale else 200)
