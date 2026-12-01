from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from .access import can_assign_team, can_edit_draft, draft_for, has_editor_role, visible_drafts, workspace_member
from .deal_forms import EvidenceForm, HandoffForm, editable_deal_fields
from .drafts import StaleDraft, advance_draft, record_event
from .models import Conflict, ContractVersion, Handoff, Membership, Source
from .readiness import material_conflict_blocker
from .review_views import closed_draft_conflict, reassign_form
from .reviews import current_reviewer, is_author, live_invitations


def workspace_action(member, handoff):
    args = [member.workspace_id, handoff.pk]
    candidate = handoff.active_candidate
    if candidate:
        reviewer = candidate.state == ContractVersion.State.INTERNAL and current_reviewer(member, candidate)
        return ("Review candidate" if reviewer else "View candidate", reverse("version_detail", args=[*args, candidate.pk]))
    if handoff.current_version_id and not handoff.pending_change:
        return ("View agreement", reverse("version_detail", args=[*args, handoff.current_version_id]))
    missing = dict(handoff.missing_details())
    if missing and missing.keys() & editable_deal_fields(member, handoff):
        return ("Complete deal details", reverse("handoff_edit", args=args))
    if has_editor_role(member) and not handoff.sources.exists():
        return ("Capture evidence", reverse("evidence_create", args=args))
    return ("Prepare scope" if has_editor_role(member) else "Inspect scope", reverse("scope_matrix", args=args))


def workspace_list(request, member):
    query = request.GET.get("q", "").strip()
    drafts = visible_drafts(member)
    if query:
        drafts = drafts.filter(Q(opportunity__icontains=query) | Q(crm_reference__icontains=query) | Q(account__name__icontains=query))
    for handoff in drafts:
        handoff.action_label, handoff.action_url = workspace_action(member, handoff)
    return render(request, "handoff/workspace.html", {
        "workspace": member.workspace, "member": member, "drafts": drafts, "query": query,
        "can_create": member.role == Membership.Role.ENGINEER,
        "invitations": live_invitations(member).select_related("version").defer("version__internal") if member.is_guest else [],
    })


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def handoff_form(request, workspace_id, handoff_id=None):
    if handoff_id is None:
        member = workspace_member(request.user, workspace_id)
        if member.role != Membership.Role.ENGINEER:
            raise PermissionDenied
        handoff = Handoff(workspace=member.workspace)
    else:
        member, handoff = draft_for(request.user, workspace_id, handoff_id)
        active = handoff.active_candidate
        if active:
            if request.method == "POST" and "reason" not in request.POST and has_editor_role(member):
                return closed_draft_conflict(request, handoff)
            return reassign_form(request, member, handoff, active)
        if not handoff.draft_open and (has_editor_role(member) or can_assign_team(member, handoff)):
            return closed_draft_conflict(request, handoff)
        if not (can_edit_draft(member, handoff) or can_assign_team(member, handoff)):
            raise PermissionDenied
    creating = handoff.pk is None
    form = HandoffForm(request.POST if request.method == "POST" else None, instance=handoff, member=member)
    status = 200
    if request.method == "POST" and form.is_valid():
        try:
            if not creating:
                advance_draft(handoff, form.cleaned_data["expected_revision"])
            form.save()
            if creating and handoff.owner_id != member.pk:
                handoff.contributors.add(member)
            record_event(handoff, request.user, "draft.created" if creating else "draft.updated", item_id=f"H-{handoff.pk}")
            messages.success(request, "Draft saved.")
            if visible_drafts(member).filter(pk=handoff.pk).exists():
                return redirect("handoff_detail", workspace_id=workspace_id, handoff_id=handoff.pk)
            return redirect("workspace", workspace_id=workspace_id)
        except StaleDraft as exc:
            form.add_error(None, str(exc))
            status = 409
    return render(request, "handoff/draft_form.html", {
        "workspace": member.workspace, "member": member, "handoff": handoff, "form": form,
        "title": "Create handoff" if creating else "Edit deal details", "action": "Save draft",
        "creating": creating, "stale": status == 409,
    }, status=status)


@login_required
def handoff_detail(request, workspace_id, handoff_id):
    member, handoff = draft_for(request.user, workspace_id, handoff_id)
    issues = Conflict.objects.filter(requirement__handoff=handoff, material=True).select_related(
        "requirement__handoff", "basis__source"
    ).order_by("requirement__number", "pk")
    open_issues = []
    for issue in issues:
        issue.blocker = material_conflict_blocker(issue)
        if issue.blocker:
            open_issues.append(issue)
    return render(request, "handoff/detail.html", {
        "member": member, "workspace": member.workspace, "handoff": handoff, "can_edit": can_edit_draft(member, handoff),
        "can_assign": can_assign_team(member, handoff) and (handoff.draft_open or handoff.active_candidate),
        "can_submit": is_author(member, handoff) and handoff.draft_open,
        "can_amend": is_author(member, handoff) and handoff.current_version_id and not handoff.pending_change,
        "open_issues": open_issues,
        "sources": handoff.sources.prefetch_related("revisions").order_by("pk"), "missing": handoff.missing_details(),
        "editable_fields": editable_deal_fields(member, handoff),
    })


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def evidence_form(request, workspace_id, handoff_id, source_id=None):
    member, handoff = draft_for(request.user, workspace_id, handoff_id)
    # An additional capture can arrive while the team reviews earlier, pinned evidence.
    if not has_editor_role(member):
        raise PermissionDenied
    if not (handoff.draft_open or (source_id and handoff.active_candidate)):
        return closed_draft_conflict(request, handoff)
    source = get_object_or_404(handoff.sources, pk=source_id) if source_id is not None else None
    form = EvidenceForm(request.POST if request.method == "POST" else None, member=member, handoff=handoff, source=source)
    status = 200
    if request.method == "POST" and form.is_valid():
        try:
            advance_draft(handoff, form.cleaned_data["expected_revision"])
        except StaleDraft as exc:
            form.add_error(None, str(exc))
            status = 409
        else:
            if source is None:
                source = Source.objects.create(handoff=handoff, category=form.cleaned_data["category"])
                number = 1
            else:
                number = source.revisions.first().number + 1
            revision = form.save(commit=False)
            revision.source, revision.number, revision.author = source, number, request.user
            revision.save()
            action = "source.captured" if number == 1 else "source.revised"
            record_event(handoff, request.user, action, item_id=f"S-{source.pk}/REV-{revision.pk}")
            messages.success(request, f"Source revision {number} saved.")
            return redirect("evidence_detail", workspace_id=workspace_id, handoff_id=handoff_id,
                            source_id=source.pk, revision_id=revision.pk)
    return render(request, "handoff/draft_form.html", {
        "member": member, "workspace": member.workspace, "handoff": handoff, "form": form, "evidence": True,
        "title": "Add source revision" if source else "Capture evidence", "action": "Save capture", "stale": status == 409,
    }, status=status)


@login_required
def evidence_detail(request, workspace_id, handoff_id, source_id, revision_id):
    member, handoff = draft_for(request.user, workspace_id, handoff_id)
    source = get_object_or_404(handoff.sources, pk=source_id)
    revision = get_object_or_404(source.revisions.select_related("author"), pk=revision_id)
    return render(request, "handoff/evidence.html", {
        "member": member, "workspace": member.workspace, "handoff": handoff, "source": source, "revision": revision,
        "revisions": source.revisions.all(),
        "can_edit": can_edit_draft(member, handoff) or (has_editor_role(member) and handoff.active_candidate),
    })
