"""Candidate-scoped authorization, invitations and lifecycle transactions."""
from datetime import timedelta

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone

from .access import draft_for, workspace_member
from .drafts import StaleDraft, advance_draft, record_event
from .models import ContractVersion, Membership, ReviewDecision, ReviewInvitation
from .readiness import validate_draft
from .snapshots import internal_snapshot, review_items, shared_snapshot


class ReviewConflict(Exception):
    pass


class InvitationClosed(Exception):
    pass


class BlockedSubmission(Exception):
    def __init__(self, blockers):
        self.blockers = blockers


def is_author(member, handoff):
    return member.role == Membership.Role.ENGINEER and member.pk == handoff.owner_id


def current_reviewer(member, version):
    handoff = version.handoff
    if member.workspace_id != handoff.workspace_id:
        return False
    if member.role == Membership.Role.LEAD:
        return member.pk == version.lead_id == handoff.lead_id
    return (member.role == Membership.Role.CUSTOMER and member.pk == version.customer_id == handoff.customer_reviewer_id
            and member.account_id == handoff.account_id == version.shared["account_id"])


def invitation_scope(member):
    """The live guest permission for queues, snapshot links and subsequent delivery reads."""
    invites = member.review_invitations.filter(
        version__handoff__workspace_id=member.workspace_id, version__handoff__account_id=member.account_id,
        version__shared__account_id=member.account_id,
        version__state__in=[ContractVersion.State.CUSTOMER, ContractVersion.State.ACCEPTED, ContractVersion.State.SUPERSEDED],
    )
    if member.role == Membership.Role.CUSTOMER:
        return invites.filter(version__customer=member, version__handoff__customer_reviewer=member)
    if member.role == Membership.Role.VIEWER:
        return invites.filter(version__handoff__viewers=member).exclude(version__customer=member)
    return invites.none()


def live_invitations(member):
    return invitation_scope(member).filter(revoked_at__isnull=True, expires_at__gt=timezone.now())


def version_for(actor, workspace_id, handoff_id, version_id, token=None):
    """Resolve the authenticated snapshot. An explicit obsolete token never falls back to another."""
    member = workspace_member(actor, workspace_id)
    if member.is_guest:
        known = member.review_invitations.filter(version_id=version_id, version__handoff_id=handoff_id,
                                                 version__handoff__workspace_id=workspace_id)
        if token:
            known = known.filter(token=token)
        if not known.exists():
            raise Http404
        invite = live_invitations(member).filter(pk__in=known).select_related("version__handoff").defer(
            "version__internal", "version__handoff__crm_context", "version__handoff__crm_reference"
        ).first()
        if not invite:
            raise InvitationClosed
        return member, invite.version, invite
    if token:
        raise Http404
    member, handoff = draft_for(actor, workspace_id, handoff_id)
    return member, get_object_or_404(handoff.versions, pk=version_id), None


@transaction.atomic
def submit(actor, workspace_id, handoff_id, expected):
    member, handoff = draft_for(actor, workspace_id, handoff_id)
    if not is_author(member, handoff):
        raise PermissionDenied
    if handoff.revision != expected:
        raise StaleDraft(handoff.revision)
    if not handoff.draft_open:
        raise ReviewConflict("This handoff has no open draft to submit.")
    blockers = validate_draft(handoff)
    if blockers:
        raise BlockedSubmission(blockers)
    if handoff.lead.user_id == handoff.customer_reviewer.user_id:
        raise ReviewConflict("Assign distinct internal and customer reviewers.")
    version = handoff.versions.create(number=handoff.next_version_number, draft_revision=expected,
                                      parent=handoff.current_version, internal=internal_snapshot(handoff),
                                      shared=shared_snapshot(handoff), lead=handoff.lead,
                                      customer=handoff.customer_reviewer, created_by=actor)
    advance_draft(handoff, expected)
    record_event(handoff, actor, "review.submitted", version_ref=version.reference)
    return version


def invitation_targets(version):
    handoff = version.handoff
    members = []
    if current_reviewer(version.customer, version) and version.customer.user.is_active:
        members.append(version.customer)
    members.extend(handoff.viewers.filter(pk__in=version.internal["viewer_ids"], role=Membership.Role.VIEWER,
                                          user__is_active=True, account_id=handoff.account_id, workspace_id=handoff.workspace_id))
    return members


def issue_invite(version, member, actor):
    now = timezone.now()
    version.invitations.filter(member=member, revoked_at__isnull=True).update(revoked_at=now)
    invite = version.invitations.create(member=member, expires_at=now + timedelta(days=7))
    record_event(version.handoff, actor, "invitation.issued", version_ref=version.reference, item_id=f"M-{member.pk}")
    return invite


def save_decision(version, member, action, item_id="", reason=""):
    receipt = version.decisions.create(actor=member.user, actor_name=member.display_name, action=action, item_id=item_id, reason=reason)
    record_event(version.handoff, member.user, f"review.{action}", item_id=item_id, reason=reason, version_ref=version.reference)
    return receipt


def retire(version, member, action, reason, item_id=""):
    save_decision(version, member, action, item_id, reason)
    version.state = ContractVersion.State.CHANGES if action == ReviewDecision.Action.CHANGES else ContractVersion.State.WITHDRAWN
    version.save(update_fields=["state"])
    version.invitations.filter(revoked_at__isnull=True).update(revoked_at=timezone.now())
    advance_draft(version.handoff, version.handoff.revision)


def decide(member, version, action, *, item_id="", reason="", invitation=None):
    """The view resolves member and version inside the same IMMEDIATE write transaction."""
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("A review decision requires a transaction.")
    actions, states = ReviewDecision.Action, ContractVersion.State
    if not current_reviewer(member, version):
        raise PermissionDenied
    internal = member.role == Membership.Role.LEAD
    if not internal and (not invitation or not live_invitations(member).filter(pk=invitation.pk, version=version).exists()):
        raise PermissionDenied
    permitted = actions.APPROVE if internal else actions.ACKNOWLEDGE
    if action not in (permitted, actions.CHANGES):
        raise PermissionDenied
    if (version.state not in (states.CHANGES, states.WITHDRAWN) and action == permitted
            and version.decisions.filter(actor=member.user, action=action).exists()):
        return
    if version.state != (states.INTERNAL if internal else states.CUSTOMER):
        raise ReviewConflict("This version is no longer awaiting your decision.")
    if action == actions.CHANGES:
        if not reason or item_id not in dict(review_items(version.shared, version.internal if internal else None)):
            raise ValueError("Choose an item on this version and enter a reason for the change.")
        retire(version, member, action, reason, item_id)
        return
    if internal:
        if not current_reviewer(version.customer, version):
            raise ReviewConflict("Withdraw this candidate and assign a current customer reviewer.")
        save_decision(version, member, action)
        version.state = states.CUSTOMER
        version.save(update_fields=["state"])
        advance_draft(version.handoff, version.handoff.revision)
        for target in invitation_targets(version):
            issue_invite(version, target, member.user)
        return
    if (not current_reviewer(version.lead, version) or version.lead.user_id == member.user_id
            or not version.decisions.filter(action=actions.APPROVE, actor_id=version.lead.user_id).exists()):
        raise ReviewConflict("A current delivery lead must approve the same version before acknowledgment.")
    handoff = version.handoff
    if version.parent_id != handoff.current_version_id:
        raise ReviewConflict("The operative baseline changed. Reload the handoff before continuing.")
    if handoff.current_version_id:
        changed = handoff.versions.filter(pk=version.parent_id, state=states.ACCEPTED).update(state=states.SUPERSEDED)
        if changed != 1:
            raise ReviewConflict("The predecessor is no longer current. Reload the handoff before continuing.")
        record_event(handoff, member.user, "version.superseded", version_ref=version.parent.reference,
                     reason=f"Accepted successor {version.reference}.")
    save_decision(version, member, action)
    version.state = states.ACCEPTED
    version.save(update_fields=["state"])
    advance_draft(handoff, handoff.revision)
    handoff.current_version = version
    handoff.save(update_fields=["current_version", "updated_at"])
    record_event(handoff, member.user, "version.accepted", version_ref=version.reference)
