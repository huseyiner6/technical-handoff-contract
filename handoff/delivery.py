"""A package is derived exclusively from the frozen shared agreement and its two sign-offs."""
import hashlib
import html
import io
import json
import re
import zipfile

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.utils import timezone

from .drafts import record_event
from .models import ContractVersion, DeliveryExport, DeliveryReceipt, Kickoff, Membership, ReviewDecision

SCHEMA_VERSION = 1
DELIVERABLE = (ContractVersion.State.ACCEPTED, ContractVersion.State.SUPERSEDED)


def is_delivery_lead(member, version):
    return member.role == Membership.Role.LEAD and member.pk == version.handoff.lead_id


def may_generate(member, version):
    return is_delivery_lead(member, version) or (
        member.role == Membership.Role.PM and version.handoff.contributors.filter(pk=member.pk).exists()
    )


def agreement(version, version_url):
    decisions = version.decisions.filter(action__in=[ReviewDecision.Action.APPROVE, ReviewDecision.Action.ACKNOWLEDGE])
    return {
        "schema_version": SCHEMA_VERSION, "contract_id": f"C-{version.pk}", "version": version.number,
        "version_url": version_url, "parent_contract_id": f"C-{version.parent_id}" if version.parent_id else None,
        "approvals": [{"receipt_id": f"D-{d.pk}", "decision": d.get_action_display(), "actor": d.actor_name,
                       "timestamp": d.occurred_at.isoformat(), "contract_id": f"C-{version.pk}"} for d in decisions],
        **version.shared,
    }


def json_bytes(document):
    return (json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def markdown(document):
    def literal(value):
        escaped = html.escape(str(value), quote=False)
        return re.sub(r"([\\`*_\[\]#!|~>])", r"\\\1", escaped).replace("\n", " ")

    def field(label, value):
        if value:
            lines.append(f"- {label}: {literal(value)}")

    d = document
    lines = [f"# {literal(d['opportunity'])}", "",
             f"Handoff H-{d['handoff_id']} · {d['contract_id']} · v{d['version']} · schema {d['schema_version']}", "",
             f"[Open the accepted agreement]({d['version_url']})", ""]
    for key, label in (("account", "Account"), ("account_id", "Account ID"), ("opportunity_ref", "Opportunity reference"),
                       ("parent_contract_id", "Predecessor"), ("owner", "Owner"), ("lead", "Implementation lead"),
                       ("customer", "Customer reviewer")):
        field(label, d[key])
    lines.extend(["", f"## Customer outcome · {d['outcome_id']}", "", literal(d["outcome"]), "", "## Scope"])
    for req in d["requirements"]:
        lines.extend(["", f"### {req['id']} · {literal(req['title'])}", ""])
        for key in ("decision", "rationale", "owner"):
            field(key.capitalize(), req[key])
        for ac in req["criteria"]:
            lines.extend(["", f"#### {ac['id']} · {literal(ac['title'])}", ""])
            for key, label in (("conditions", "Operating conditions"), ("procedure", "Verification procedure"),
                               ("pass_rule", "Pass condition"), ("owner", "Verification owner")):
                field(label, ac[key])
        for note in req["notes"]:
            lines.extend(["", f"#### {note['id']} · {literal(note['kind'])}", ""])
            for key in ("description", "status", "owner", "action", "due_point", "consequence"):
                field(key.replace("_", " ").capitalize(), note[key])
        lines.extend(["", "#### Evidence references", ""])
        for link in req["evidence"]:
            field(f"{link['id']} · {link['relation']}", link["excerpt"] or "Reference only")
    if d["poc_dispositions"]:
        lines.extend(["", "## POC dispositions"])
        for row in d["poc_dispositions"]:
            lines.extend(["", f"### {row['id']}", ""])
            for key in ("criterion", "limitation", "exclusion"):
                field(key.capitalize(), row[key])
    lines.extend(["", f"## Go-live definition · {d['go_live_id']}", "", literal(d["go_live"]), ""])
    field("Criteria", ", ".join(d["go_live_criteria"]))
    field("Dependencies", ", ".join(d["go_live_dependencies"]))
    lines.extend(["", "## Approval receipts", ""])
    for approval in d["approvals"]:
        lines.append(f"- {approval['receipt_id']} · {approval['decision']} · {literal(approval['actor'])} · "
                     f"{approval['timestamp']} · {approval['contract_id']}")
    return ("\n".join(lines) + "\n").encode("utf-8")


def current_export(version):
    return version.exports.filter(restricted_at__isnull=True).order_by("-pk").first()


def generate(member, version, url):
    if not may_generate(member, version):
        raise PermissionDenied
    existing = current_export(version)
    if existing:
        return existing
    previous = version.exports.order_by("pk").first()
    url = previous.version_url if previous else url
    digest = hashlib.sha256(json_bytes(agreement(version, url))).hexdigest()
    export = DeliveryExport.objects.create(version=version, schema_version=SCHEMA_VERSION, digest=digest,
                                          version_url=url, actor=member.user)
    record_event(version.handoff, member.user, "delivery.exported", version_ref=version.reference, item_id=f"E-{export.pk}")
    return export


def files(version, export, extension):
    if not export or extension not in ("md", "json", "zip"):
        raise Http404
    doc = agreement(version, export.version_url)
    data = json_bytes(doc)
    if hashlib.sha256(data).hexdigest() != export.digest:
        raise Http404
    stem = f"handoff-{version.handoff_id}-v{version.number}"
    if extension == "zip":
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as package:
            package.writestr(stem + ".md", markdown(doc))
            package.writestr(stem + ".json", data)
        return stem + ".zip", "application/zip", buffer.getvalue()
    if extension == "md":
        return stem + ".md", "text/markdown; charset=utf-8", markdown(doc)
    return stem + ".json", "application/json", data


def verify(member, version, upload, destination):
    if not is_delivery_lead(member, version):
        raise PermissionDenied
    export = current_export(version)
    digest = hashlib.sha256()
    for chunk in upload.chunks():
        digest.update(chunk)
    if not export or digest.hexdigest() != export.digest:
        raise ValueError("Choose the unchanged JSON downloaded for this handoff and version.")
    receipt, created = DeliveryReceipt.objects.get_or_create(export=export, defaults={"actor": member.user, "destination": destination})
    if created:
        record_event(version.handoff, member.user, "delivery.confirmed", version_ref=version.reference, item_id=f"DR-{receipt.pk}")
    elif receipt.destination != destination:
        raise ValueError("This export already has a receipt at the recorded destination.")
    return receipt


def record_kickoff(member, version, held_on):
    if not is_delivery_lead(member, version):
        raise PermissionDenied
    handoff = version.handoff
    existing = getattr(handoff, "kickoff", None)
    if existing:
        if existing.version_id == version.pk and existing.held_on == held_on:
            return existing
        raise ValueError("A kickoff has already been recorded for this handoff.")
    accepted_at = version.decisions.get(action=ReviewDecision.Action.ACKNOWLEDGE).occurred_at
    successor_ack = ReviewDecision.objects.filter(version__parent=version, action=ReviewDecision.Action.ACKNOWLEDGE).first()
    if held_on > timezone.localdate() or held_on < timezone.localdate(accepted_at) or (
        successor_ack and held_on > timezone.localdate(successor_ack.occurred_at)
    ):
        raise ValueError("Enter a date on which this accepted version was current, up to today (UTC).")
    kickoff = Kickoff.objects.create(version=version, handoff=handoff, held_on=held_on, actor=member.user)
    record_event(handoff, member.user, "kickoff.recorded", version_ref=version.reference, item_id=f"K-{kickoff.pk}",
                 reason=f"Kickoff held on {held_on.isoformat()} (UTC).")
    return kickoff
