from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404

from .models import Membership


def memberships_for(actor):
    if not actor.is_authenticated:
        return Membership.objects.none()
    return Membership.objects.select_related("workspace", "user", "account").filter(user=actor)


def workspace_shell_for_error(request):
    """Recover only the viewer's own workspace navigation on a failed deep link."""
    match = request.resolver_match
    workspace_id = match.kwargs.get("workspace_id") if match else None
    if not workspace_id or not request.user.is_authenticated:
        return {}
    member = memberships_for(request.user).filter(workspace_id=workspace_id).first()
    return {"member": member, "workspace": member.workspace, "error_page": True} if member else {}


def workspace_member(actor, workspace_id, *, admin=False):
    membership = get_object_or_404(memberships_for(actor), workspace_id=workspace_id)
    if admin and not membership.is_admin:
        raise PermissionDenied
    return membership


def visible_drafts(member):
    """Raw draft access requires a current internal role plus an explicit assignment."""
    from django.db.models import Q
    from .models import Handoff

    if member.is_guest:
        return Handoff.objects.none()
    assigned = Q(contributors=member)
    if member.role == Membership.Role.ENGINEER:
        assigned |= Q(owner=member)
    if member.role == Membership.Role.LEAD:
        assigned |= Q(lead=member)
    return member.workspace.handoffs.filter(assigned).select_related(
        "account", "owner__user", "lead__user", "customer_reviewer__user"
    ).distinct()


def draft_for(actor, workspace_id, handoff_id, *, write=False):
    member = workspace_member(actor, workspace_id)
    handoff = get_object_or_404(visible_drafts(member), pk=handoff_id)
    if write and not can_edit_draft(member, handoff):
        raise PermissionDenied
    return member, handoff


def can_edit_draft(member, handoff):
    # Call after assignment has been checked with draft_for or visible_drafts.
    return has_editor_role(member) and handoff.draft_open


def has_editor_role(member):
    return member.role in (Membership.Role.ENGINEER, Membership.Role.AE, Membership.Role.PM)


def can_assign_team(member, handoff):
    return not member.is_guest and (member.is_admin or (
        member.role == Membership.Role.ENGINEER and member.pk == handoff.owner_id
    ))
