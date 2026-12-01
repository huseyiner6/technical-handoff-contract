from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from .access import can_assign_team, draft_for, workspace_member
from .deal_forms import MemberChoice
from .drafts import StaleDraft, record_event
from .models import ContractVersion, Membership, ReviewDecision
from .reviews import (BlockedSubmission, InvitationClosed, ReviewConflict, current_reviewer, decide, invitation_targets,
                      is_author, issue_invite, live_invitations, retire, submit, version_for)
from .snapshots import review_items, shared_snapshot


def notice(request, title, message, status=409):
    return render(request, "handoff/review_notice.html", {"title": title, "message": message}, status=status)


class RevisionForm(forms.Form):
    expected_revision = forms.IntegerField(min_value=1)


@login_required
@require_POST
def submit_candidate(request, workspace_id, handoff_id):
    form = RevisionForm(request.POST)
    if not form.is_valid():
        return notice(request, "Revision required", "Reload the draft and submit its current revision.", 400)
    try:
        version = submit(request.user, workspace_id, handoff_id, form.cleaned_data["expected_revision"])
    except BlockedSubmission as exc:
        member, handoff = draft_for(request.user, workspace_id, handoff_id)
        return render(request, "handoff/submission_blocked.html", {"workspace": member.workspace, "handoff": handoff,
                      "blockers": exc.blockers, "can_edit": True}, status=422)
    except (StaleDraft, ReviewConflict) as exc:
        return notice(request, "Submission unavailable", str(exc))
    return redirect("version_detail", workspace_id, handoff_id, version.pk)


@login_required
@require_GET
def draft_preview(request, workspace_id, handoff_id):
    member, handoff = draft_for(request.user, workspace_id, handoff_id)
    if not handoff.draft_open:
        raise Http404
    return render(request, "handoff/review.html", {"workspace": member.workspace, "shared": shared_snapshot(handoff),
                  "preview": True, "handoff_id": handoff_id, "draft_revision": handoff.revision})


def manage_allowed(member, version):
    return (can_assign_team(member, version.handoff) or
            (member.role == Membership.Role.LEAD and current_reviewer(member, version)))


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def version_detail(request, workspace_id, handoff_id, version_id, token=None, preview=False):
    try:
        member, version, invitation = version_for(request.user, workspace_id, handoff_id, version_id, token)
    except InvitationClosed:
        return notice(request, "Review invitation unavailable",
                      "Ask the handoff owner for a current invitation. This link can no longer be used.", 410)
    if member.is_guest and preview:
        raise Http404
    if member.is_guest and not token:
        if request.method == "POST":
            raise PermissionDenied
        return redirect("invited_version", workspace_id, handoff_id, version_id, invitation.token)
    actions, states = ReviewDecision.Action, ContractVersion.State
    reason_error = ""
    if request.method == "POST":
        if preview:
            raise PermissionDenied
        action = request.POST.get("action")
        reason = request.POST.get("reason", "").strip()
        item_id = request.POST.get("item_id", "")
        try:
            if action == actions.WITHDRAW:
                if not can_assign_team(member, version.handoff):
                    raise PermissionDenied
                if version.state not in ContractVersion.ACTIVE:
                    raise ReviewConflict("This version has already left review.")
                if not reason:
                    raise ValueError("Enter a reason for withdrawing this version.")
                retire(version, member, action, reason)
            else:
                decide(member, version, action, item_id=item_id, reason=reason, invitation=invitation)
        except ValueError as exc:
            reason_error = str(exc)
        except ReviewConflict as exc:
            return notice(request, "Review closed", str(exc))
        else:
            if member.is_guest and action == actions.CHANGES:
                messages.success(request, f"Changes requested on {version.reference} for {item_id}. The handoff owner can now revise it.")
                return redirect("workspace", workspace_id)
            return redirect(request.path)
    private = None if member.is_guest or preview else version.internal
    reviewer = current_reviewer(member, version) and not preview
    can_approve = reviewer and member.role == Membership.Role.LEAD and version.state == states.INTERNAL
    can_ack = reviewer and member.role == Membership.Role.CUSTOMER and version.state == states.CUSTOMER
    decisions = version.decisions.all()
    if member.is_guest or preview:
        decisions = decisions.filter(action__in=[actions.APPROVE, actions.ACKNOWLEDGE])
    context = {
        "member": member, "workspace": member.workspace, "handoff_id": handoff_id, "number": version.number,
        "version_id": version.pk, "state": version.get_state_display(), "shared": version.shared, "private": private,
        "preview": preview, "can_approve": can_approve, "can_ack": can_ack, "reason_error": reason_error,
        "items": review_items(version.shared, private) if can_approve or can_ack else [], "decisions": decisions,
        "can_withdraw": private is not None and can_assign_team(member, version.handoff) and version.state in ContractVersion.ACTIVE,
    }
    if private is not None and manage_allowed(member, version) and version.state in (states.CUSTOMER, states.ACCEPTED, states.SUPERSEDED):
        invites = {i.member_id: i for i in version.invitations.filter(revoked_at__isnull=True)}
        context["recipients"] = [(target, invites.get(target.pk)) for target in invitation_targets(version)]
        context["now"] = timezone.now()
    return render(request, "handoff/review.html", context, status=400 if reason_error else 200)


@login_required
@require_POST
@transaction.atomic
def manage_invitation(request, workspace_id, handoff_id, version_id, member_id):
    member, handoff = draft_for(request.user, workspace_id, handoff_id)
    version = get_object_or_404(handoff.versions, pk=version_id)
    if not manage_allowed(member, version):
        raise PermissionDenied
    if version.state not in [ContractVersion.State.CUSTOMER, ContractVersion.State.ACCEPTED, ContractVersion.State.SUPERSEDED]:
        return notice(request, "Invitation unavailable", "This version is closed to customer review.")
    targets = {m.pk: m for m in invitation_targets(version)}
    if member_id not in targets:
        raise Http404
    if request.POST.get("action") == "issue":
        issue_invite(version, targets[member_id], request.user)
        messages.success(request, "New seven-day invitation issued.")
    elif request.POST.get("action") == "revoke":
        changed = version.invitations.filter(member_id=member_id, revoked_at__isnull=True).update(revoked_at=timezone.now())
        if changed:
            record_event(handoff, request.user, "invitation.revoked", version_ref=version.reference, item_id=f"M-{member_id}")
        messages.success(request, "Invitation revoked.")
    else:
        return notice(request, "Choose an invitation action", "Use Issue invitation or Revoke invitation.", 400)
    return redirect("version_detail", workspace_id, handoff_id, version_id)


class ReassignForm(RevisionForm):
    expected_revision = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    lead = MemberChoice(queryset=Membership.objects.none(), label="Implementation lead")
    customer_reviewer = MemberChoice(queryset=Membership.objects.none(), label="Customer technical reviewer")
    reason = forms.CharField(max_length=2000, label="Reason for reassignment", widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, handoff, **kwargs):
        super().__init__(*args, **kwargs)
        self.handoff = handoff
        members = handoff.workspace.memberships.select_related("user", "account").filter(user__is_active=True)
        self.fields["lead"].queryset = members.filter(role=Membership.Role.LEAD)
        self.fields["customer_reviewer"].queryset = members.filter(role=Membership.Role.CUSTOMER, account_id=handoff.account_id)
        self.initial.update(lead=handoff.lead_id, customer_reviewer=handoff.customer_reviewer_id, expected_revision=handoff.revision)

    def clean(self):
        data = super().clean()
        if data.get("lead") == self.handoff.lead and data.get("customer_reviewer") == self.handoff.customer_reviewer:
            raise forms.ValidationError("Choose a different reviewer to withdraw this candidate.")
        return data


def reassign_form(request, member, handoff, version):
    if not can_assign_team(member, handoff):
        raise PermissionDenied
    form = ReassignForm(request.POST if request.method == "POST" else None, handoff=handoff)
    if request.method == "POST" and form.is_valid():
        if form.cleaned_data["expected_revision"] != handoff.revision:
            return notice(request, "Revision conflict", str(StaleDraft(handoff.revision)))
        retire(version, member, ReviewDecision.Action.WITHDRAW, form.cleaned_data["reason"])
        handoff.lead = form.cleaned_data["lead"]
        handoff.customer_reviewer = form.cleaned_data["customer_reviewer"]
        handoff.save(update_fields=["lead", "customer_reviewer"])
        record_event(handoff, member.user, "review.reassigned", reason=form.cleaned_data["reason"], version_ref=version.reference)
        messages.success(request, f"{version.reference} was withdrawn. Submit a new candidate for both reviewers.")
        return redirect("handoff_detail", member.workspace_id, handoff.pk)
    return render(request, "handoff/draft_form.html", {"member": member, "workspace": member.workspace, "handoff": handoff,
                  "form": form, "title": "Reassign reviewers", "action": "Withdraw and reassign"})


@login_required
@never_cache
@require_GET
def review_queue(request, workspace_id):
    member = workspace_member(request.user, workspace_id)
    internal = ContractVersion.objects.none()
    invites = []
    if member.is_guest:
        invites = live_invitations(member).select_related("version").defer("version__internal")
    elif member.role == Membership.Role.LEAD:
        internal = member.internal_reviews.filter(handoff__workspace=member.workspace, handoff__lead=member,
                                                 state=ContractVersion.State.INTERNAL).defer("internal")
    return render(request, "handoff/review_queue.html", {"member": member, "workspace": member.workspace,
                  "internal_reviews": internal, "invitations": invites})

