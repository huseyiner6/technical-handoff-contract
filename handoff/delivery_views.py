from datetime import timedelta
from urllib.parse import quote

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import delivery
from .access import draft_for, workspace_member
from .models import ChangeRequest, SourceRevision
from .retention import erase_revision
from .review_views import notice
from .reviews import InvitationClosed, live_invitations, version_for


class VerifyForm(forms.Form):
    agreement_file = forms.FileField(label="Saved JSON agreement")
    destination = forms.CharField(max_length=500, label="Destination reference",
                                  help_text="Enter the project folder or repository reference where you saved the files.")


class KickoffForm(forms.Form):
    held_on = forms.DateField(label="Kickoff date (UTC)", widget=forms.DateInput(attrs={"type": "date"}))


def unavailable(request):
    return notice(request, "Invitation unavailable", "Ask the handoff owner for a current invitation.", 410)


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def delivery_page(request, workspace_id, handoff_id, version_id, extension=None):
    try:
        member, version, _ = version_for(request.user, workspace_id, handoff_id, version_id)
    except InvitationClosed:
        return unavailable(request)
    if version.state not in delivery.DELIVERABLE:
        raise Http404
    if extension:
        if request.method != "GET":
            return HttpResponse(status=405, headers={"Allow": "GET"})
        name, mime, data = delivery.files(version, delivery.current_export(version), extension)
        return HttpResponse(data, content_type=mime, headers={"Content-Disposition": f'attachment; filename="{name}"'})
    can_generate = delivery.may_generate(member, version)
    lead = delivery.is_delivery_lead(member, version)
    action = request.POST.get("action") if request.method == "POST" else None
    verify_form = VerifyForm(request.POST, request.FILES) if action == "verify" else VerifyForm()
    kickoff_form = KickoffForm(request.POST) if action == "kickoff" else KickoffForm(initial={"held_on": timezone.localdate()})
    url = request.build_absolute_uri(reverse("version_detail", args=[workspace_id, handoff_id, version_id]))
    if request.method == "POST":
        if action == "generate":
            delivery.generate(member, version, url)
            messages.success(request, f"Package ready for {version.reference}.")
            return redirect(request.path)
        if not lead:
            raise PermissionDenied
        if action not in ("verify", "kickoff"):
            raise Http404
        form = verify_form if action == "verify" else kickoff_form
        if form.is_valid():
            try:
                if action == "verify":
                    receipt = delivery.verify(member, version, form.cleaned_data["agreement_file"], form.cleaned_data["destination"])
                    message = f"Receipt DR-{receipt.pk} confirms {version.reference}."
                else:
                    delivery.record_kickoff(member, version, form.cleaned_data["held_on"])
                    message = f"Kickoff recorded against {version.reference}."
            except ValueError as exc:
                if action == "verify":
                    filename = form.cleaned_data["agreement_file"].name
                    form.add_error(None, f"{filename} · {version.reference}. {exc}")
                else:
                    form.add_error("held_on", f"{version.reference}. {exc}")
            else:
                messages.success(request, message)
                return redirect(request.path)
    export = delivery.current_export(version)
    doc = delivery.agreement(version, export.version_url if export else url)
    return render(request, "handoff/delivery.html", {
        "member": member, "workspace": member.workspace, "version": version, "shared": version.shared,
        "approvals": doc["approvals"], "export": export, "can_generate": can_generate, "lead": lead,
        "verify_form": verify_form, "kickoff_form": kickoff_form, "kickoff": getattr(version.handoff, "kickoff", None),
        "previous_receipts": version.exports.filter(restricted_at__isnull=False, receipt__isnull=False).select_related("receipt"),
    }, status=400 if request.method == "POST" else 200)


SHARED_EVENTS = {
    "review.approve": "Approved for delivery", "review.acknowledge": "Acknowledged in full",
    "version.accepted": "Version accepted", "version.superseded": "Version superseded",
    "delivery.exported": "Delivery package generated", "delivery.confirmed": "Delivery receipt confirmed",
    "kickoff.recorded": "Kickoff recorded", "retention.shared_restricted": "Shared material removed",
}
EVENT_LABELS = {
    **SHARED_EVENTS, "review.submitted": "Submitted for review", "review.withdraw": "Review withdrawn",
    "retention.capture_restricted": "Frozen source capture removed",
    "review.changes": "Changes requested", "amendment.requested": "Amendment requested",
    "retention.raw_removed": "Raw capture removed", "retention.shared_removed": "Published excerpt removed",
}


@login_required
@never_cache
@require_GET
def history(request, workspace_id, handoff_id, version_id=None):
    if version_id:
        try:
            member, version, _ = version_for(request.user, workspace_id, handoff_id, version_id)
        except InvitationClosed:
            return unavailable(request)
        handoff = version.handoff
    else:
        member, handoff = draft_for(request.user, workspace_id, handoff_id)
    versions = handoff.versions.only("id", "number", "draft_revision", "parent").order_by("number")
    events = handoff.events.select_related("actor")
    if member.is_guest:
        versions = versions.filter(pk__in=live_invitations(member).values("version_id"))
    by_ref = {v.reference: v for v in versions}
    if member.is_guest:
        events = events.filter(action__in=SHARED_EVENTS, version_ref__in=by_ref.keys())
    changes = {} if member.is_guest else {
        f"CR-{c.pk}": c for c in ChangeRequest.objects.filter(predecessor__handoff=handoff)
    }
    visible_amendments = {
        change.predecessor_id: change for change in ChangeRequest.objects.filter(
            predecessor_id__in=[v.parent_id for v in by_ref.values() if v.parent_id]
        )
    } if member.is_guest else {}
    rows = []
    for event in events:
        linked = by_ref.get(event.version_ref)
        if not linked and not event.action.startswith("retention.") and event.version_ref.startswith("draft-"):
            revision = int(event.version_ref.removeprefix("draft-"))
            linked = next((v for v in by_ref.values() if v.draft_revision >= revision), None)
        change = changes.get(event.item_id)
        if member.is_guest and event.action == "review.approve":
            change = visible_amendments.get(linked.parent_id)
        reason = change.rationale if change else event.reason
        if member.is_guest and not change and event.action != "kickoff.recorded":
            reason = ""
        item_ids = change.affected_ids if change else ([event.item_id] if event.item_id else [])
        items = []
        for item in item_ids:
            link = ""
            if linked and item.startswith(("R-", "AC-", "N-", "GL-", "O-", "POC-")) and event.action != "scope.item.removed":
                link = reverse("version_detail", args=[workspace_id, handoff_id, linked.pk]) + "#" + quote(item)
            elif not member.is_guest and item.startswith("S-") and "/REV-" in item:
                source, revision = item.removeprefix("S-").split("/REV-")
                if source.isdecimal() and revision.isdecimal():
                    link = reverse("evidence_detail", args=[workspace_id, handoff_id, source, revision])
            items.append((item, link))
        rows.append({"event": event, "label": EVENT_LABELS.get(event.action, event.action.replace(".", " ").replace("_", " ").capitalize()),
                     "version": linked, "reason": reason, "items": items})
    return render(request, "handoff/history.html", {"member": member, "workspace": member.workspace,
                  "handoff_id": handoff_id, "events": rows})


class RetentionForm(forms.Form):
    raw_retention_days = forms.IntegerField(label="Raw capture retention (days)", required=False, min_value=1, max_value=36500,
                                           help_text="Leave blank to keep raw captures until an administrator removes them.")


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def retention(request, workspace_id):
    member = workspace_member(request.user, workspace_id, admin=True)
    workspace = member.workspace
    form = RetentionForm(initial={"raw_retention_days": workspace.raw_retention_days})
    if request.method == "POST":
        if request.POST.get("action") == "save":
            form = RetentionForm(request.POST)
            if form.is_valid():
                workspace.raw_retention_days = form.cleaned_data["raw_retention_days"]
                workspace.save(update_fields=["raw_retention_days"])
                messages.success(request, "Retention settings saved.")
                return redirect(request.path)
        elif request.POST.get("action") == "apply" and workspace.raw_retention_days:
            due = SourceRevision.objects.filter(source__handoff__workspace=workspace, raw_removed_at__isnull=True,
                                               captured_at__lte=timezone.now() - timedelta(days=workspace.raw_retention_days))
            count = 0
            for rev in due.order_by("pk"):
                erase_revision(rev.source.handoff, rev, request.user, include_shared=False)
                count += 1
            messages.success(request, f"Removed {count} expired raw captures.")
            return redirect(request.path)
        else:
            raise Http404
    return render(request, "handoff/retention.html", {"member": member, "workspace": workspace, "form": form})


@login_required
@never_cache
@require_POST
@transaction.atomic
def remove_capture(request, workspace_id, handoff_id, source_id, revision_id):
    member, handoff = draft_for(request.user, workspace_id, handoff_id)
    if not member.is_admin:
        raise PermissionDenied
    revision = get_object_or_404(SourceRevision, pk=revision_id, source_id=source_id, source__handoff=handoff)
    scope = request.POST.get("scope")
    if scope not in ("raw", "published"):
        return notice(request, "Choose removal scope", "Choose raw capture or raw and published text.", 400)
    erase_revision(handoff, revision, request.user, include_shared=scope == "published")
    messages.success(request, "Source removal recorded.")
    return redirect("evidence_detail", workspace_id, handoff_id, source_id, revision_id)
