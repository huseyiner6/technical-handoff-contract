"""Freeze the two visibility levels from the same draft transaction."""
from .models import Conflict, PocDisposition, SourceRevision


def owner_name(member):
    return member.display_name if member else ""


def revision_ref(revision):
    return f"S-{revision.source_id}/REV-{revision.pk}"


def shared_snapshot(handoff):
    # Only deliberately customer-facing fields enter this document. In particular a CRM
    # link, artifact title, locator, conflict narrative and private capture are internal.
    reference = handoff.crm_reference
    if "://" in reference or reference.lower().startswith("www."):
        reference = ""
    requirements = []
    for req in handoff.requirements.select_related("owner__user").prefetch_related(
        "criteria__owner__user", "notes__owner__user", "evidence__revision"
    ):
        requirements.append({
            "id": req.item_id, "title": req.title, "decision": req.get_decision_display(),
            "rationale": req.rationale, "owner": owner_name(req.owner),
            "criteria": [{
                "id": ac.item_id, "title": ac.title, "conditions": ac.conditions, "procedure": ac.procedure,
                "pass_rule": ac.pass_rule, "owner": owner_name(ac.owner),
            } for ac in req.criteria.all()],
            "notes": [{
                "id": note.item_id, "kind": note.get_kind_display(), "description": note.description,
                "status": note.get_status_display(), "consequence": note.consequence, "owner": owner_name(note.owner),
                "action": note.action, "due_point": note.due_point,
            } for note in req.notes.all()],
            "evidence": [{"id": revision_ref(link.revision), "relation": link.get_relation_display(),
                          "excerpt": link.revision.published_excerpt} for link in req.evidence.all()],
        })
    dispositions = PocDisposition.objects.filter(revision__source__handoff=handoff).select_related("criterion")
    return {
        "handoff_id": handoff.pk, "account_id": handoff.account_id, "account": handoff.account.name if handoff.account_id else "",
        "opportunity": handoff.opportunity or reference or f"Handoff {handoff.pk}", "opportunity_ref": reference,
        "owner": owner_name(handoff.owner), "lead": owner_name(handoff.lead), "customer": owner_name(handoff.customer_reviewer),
        "outcome_id": f"O-{handoff.pk}", "outcome": handoff.outcome, "requirements": requirements,
        "poc_dispositions": [{"id": d.item_id, "criterion": d.criterion.item_id if d.criterion_id else "",
                              "exclusion": d.exclusion, "limitation": d.limitation} for d in dispositions.order_by("pk")],
        "go_live_id": f"GL-{handoff.pk}", "go_live": handoff.go_live,
        "go_live_criteria": [ac.item_id for ac in handoff.go_live_criteria.all()],
        "go_live_dependencies": [n.item_id for n in handoff.go_live_dependencies.order_by("pk")],
    }


def internal_snapshot(handoff):
    sources = []
    for rev in SourceRevision.objects.filter(source__handoff=handoff).select_related("source", "author").order_by("source_id", "number"):
        sources.append({"id": revision_ref(rev), "type": rev.source.get_category_display(), "title": rev.title,
                        "version": rev.source_version, "number": rev.number, "origin": rev.origin, "locator": rev.locator,
                        "url": rev.external_url, "kind": rev.get_kind_display(), "private_excerpt": rev.private_excerpt,
                        "published_excerpt": rev.published_excerpt, "captured_at": rev.captured_at.isoformat(),
                        "author": rev.author.get_full_name() or rev.author.username, "criterion": rev.criterion,
                        "expected": rev.expected, "observed": rev.observed, "result": rev.get_result_display()})
    conflicts = []
    for issue in Conflict.objects.filter(requirement__handoff=handoff).select_related(
        "requirement", "first", "second", "basis", "recorded_by"
    ).order_by("pk"):
        conflicts.append({"id": issue.item_id, "requirement": issue.requirement.item_id,
                          "claim": issue.disputed_claim, "first": revision_ref(issue.first),
                          "second": revision_ref(issue.second), "material": issue.material, "commercial": issue.commercial,
                          "resolution": issue.resolution, "parties": issue.parties, "date": str(issue.resolved_on or ""),
                          "basis": revision_ref(issue.basis) if issue.basis_id else "",
                          "recorded_by": (issue.recorded_by.get_full_name() or issue.recorded_by.username) if issue.recorded_by else ""})
    return {"sources": sources, "conflicts": conflicts, "crm_reference": handoff.crm_reference,
            "crm_context": handoff.crm_context, "customer_contact": handoff.customer_contact,
            "signature_date": str(handoff.signature_date or ""), "viewer_ids": list(handoff.viewers.values_list("pk", flat=True))}


def review_items(shared, private=None):
    items = [(shared["outcome_id"], "Customer outcome"), (shared["go_live_id"], "Go-live definition")]
    for req in shared["requirements"]:
        items.append((req["id"], req["title"]))
        items.extend((ac["id"], ac["title"]) for ac in req["criteria"])
        items.extend((n["id"], n["description"]) for n in req["notes"])
        items.extend((e["id"], "Evidence reference") for e in req["evidence"])
    items.extend((d["id"], "POC disposition") for d in shared["poc_dispositions"])
    if private:
        items.extend((i["id"], "Evidence conflict") for i in private["conflicts"])
        items.extend((s["id"], s["title"]) for s in private["sources"])
    return list(dict(items).items())
