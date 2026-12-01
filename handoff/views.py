from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from .access import memberships_for, workspace_member, workspace_shell_for_error
from .deal_views import workspace_list
from .forms import AccountForm, LocalUserForm, MembershipForm, WorkspaceForm
from .models import ContractVersion, Membership, ReviewDecision
from .reviews import retire
from django.db.models import Q
from django.utils import timezone


@require_http_methods(["GET", "POST"])
def register(request):
    if request.user.is_authenticated:
        return redirect("home")
    form = LocalUserForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        login(request, form.save())
        return redirect("home")
    return render(request, "handoff/auth.html", {"form": form, "registering": True})


@login_required
def home(request):
    return render(request, "handoff/home.html", {"memberships": memberships_for(request.user)})


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def create_workspace(request):
    form = WorkspaceForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        workspace = form.save()
        Membership.objects.create(workspace=workspace, user=request.user,
                                  role=Membership.Role.ENGINEER, is_admin=True)
        messages.success(request, "Workspace created.")
        return redirect("workspace", workspace_id=workspace.pk)
    return render(request, "handoff/form.html", {"form": form, "title": "Create workspace",
                                                 "action": "Create workspace", "back": "home"})


@login_required
def workspace(request, workspace_id):
    member = workspace_member(request.user, workspace_id)
    return workspace_list(request, member)


@login_required
def people(request, workspace_id):
    member = workspace_member(request.user, workspace_id, admin=True)
    return render(request, "handoff/people.html", {
        "member": member, "workspace": member.workspace,
        "members": member.workspace.memberships.select_related("user", "account"),
        "accounts": member.workspace.accounts.all(),
    })


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def member_form(request, workspace_id, member_id=None):
    actor = workspace_member(request.user, workspace_id, admin=True)
    workspace = actor.workspace
    target = get_object_or_404(workspace.memberships, pk=member_id) if member_id else None
    form = MembershipForm(request.POST if request.method == "POST" else None,
                          workspace=workspace, member=target)
    if request.method == "POST" and form.is_valid():
        previous = (target.role, target.account_id) if target else None
        updated = form.save()
        if previous and previous != (updated.role, updated.account_id):
            updated.review_invitations.filter(revoked_at__isnull=True).update(revoked_at=timezone.now())
            assigned = ContractVersion.objects.filter(handoff__workspace=workspace, state__in=ContractVersion.ACTIVE)
            for version in assigned.filter(Q(lead=updated) | Q(customer=updated)):
                retire(version, actor, ReviewDecision.Action.WITHDRAW, "The assigned reviewer's membership changed.")
        messages.success(request, "Member settings saved.")
        return redirect("people", workspace_id=workspace.pk)
    return render(request, "handoff/form.html", {"member": actor, "workspace": workspace,
                                                  "form": form, "title": "Edit member" if target else "Add member",
                                                  "action": "Save member", "back": "people"})


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def create_account(request, workspace_id):
    member = workspace_member(request.user, workspace_id, admin=True)
    form = AccountForm(request.POST if request.method == "POST" else None, workspace=member.workspace)
    if request.method == "POST" and form.is_valid():
        account = form.save(commit=False)
        account.workspace = member.workspace
        account.save()
        messages.success(request, "Customer account created.")
        return redirect("people", workspace_id=workspace_id)
    return render(request, "handoff/form.html", {"member": member, "workspace": member.workspace,
                                                  "form": form, "title": "Add customer account",
                                                  "action": "Create account", "back": "people"})


def permission_denied(request, exception):
    return render(request, "403.html", workspace_shell_for_error(request), status=403)


def page_not_found(request, exception):
    return render(request, "404.html", workspace_shell_for_error(request), status=404)
