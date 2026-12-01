"""Remove one capture while preserving provenance and its stable references."""
from copy import deepcopy

from django.db import transaction
from django.utils import timezone

from .drafts import advance_draft, record_event
from .models import ChangeRequest, Conflict, DeliveryReceipt, PocDisposition, ReviewDecision, ScopeNote, SourceRevision
from .snapshots import revision_ref


def scrub(text, terms, marker):
    if not isinstance(text, str):
        return text
    for term in terms:
        if term in text:
            text = text.replace(term, marker)
    return text


# Human-authored content may repeat a captured passage. IDs, labels, timestamps and
# relationship tokens retain their types and values in both frozen projections.
TEXT_KEYS = {
    "account", "opportunity", "opportunity_ref", "outcome", "go_live", "title", "rationale", "conditions",
    "procedure", "pass_rule", "description", "consequence", "action", "due_point", "excerpt", "exclusion",
    "limitation", "origin", "locator", "url", "private_excerpt", "published_excerpt", "criterion", "expected",
    "observed", "claim", "resolution", "parties", "crm_reference", "crm_context", "customer_contact",
}
SOURCE_FIELDS = ("private_excerpt", "external_url", "criterion", "expected", "observed")


def scrub_document(document, terms, marker, keys=TEXT_KEYS):
    if isinstance(document, list):
        for item in document:
            scrub_document(item, terms, marker, keys)
    elif isinstance(document, dict):
        for key, value in document.items():
            if key in keys and isinstance(value, str):
                document[key] = scrub(value, terms, marker)
            else:
                scrub_document(value, terms, marker, keys)


def scrub_rows(rows, fields, terms, marker):
    for row in rows:
        changed = []
        for field in fields:
            previous = getattr(row, field)
            clean = scrub(previous, terms, marker)
            if clean != previous:
                setattr(row, field, clean)
                changed.append(field)
        if changed:
            row.save(update_fields=changed)


@transaction.atomic
def erase_revision(handoff, revision, actor, *, include_shared):
    if revision.shared_removed_at or (revision.raw_removed_at and not include_shared):
        return
    now = timezone.now()
    marker = f"[Removed {now.date().isoformat()}]"
    reference = revision_ref(revision)
    fields = list(SOURCE_FIELDS) if not revision.raw_removed_at else []
    terms = {getattr(revision, key) for key in fields}
    if include_shared:
        terms.add(revision.published_excerpt)
    terms = sorted((s for s in terms if s), key=len, reverse=True)

    if not revision.raw_removed_at:
        revision.private_excerpt = marker
        revision.external_url = revision.observed = revision.expected = revision.criterion = revision.result = ""
        revision.raw_removed_at = now
    if include_shared:
        revision.published_excerpt = marker
        revision.shared_removed_at = now
    revision.save()
    for version in handoff.versions.all():
        before = deepcopy(version.shared)
        source_in_version = False
        scrub_document(version.internal, terms, marker, TEXT_KEYS if include_shared else TEXT_KEYS - {"published_excerpt"})
        if include_shared:
            scrub_document(version.shared, terms, marker)
        for row in version.internal["sources"]:
            if row["id"] == reference:
                source_in_version = True
                row.update(private_excerpt=revision.private_excerpt, published_excerpt=revision.published_excerpt,
                           url="", criterion="", expected="", observed="", result="",
                           raw_removed_at=revision.raw_removed_at.isoformat())
                if include_shared:
                    row["shared_removed_at"] = now.isoformat()
        if include_shared:
            for req in version.shared["requirements"]:
                for link in req["evidence"]:
                    if link["id"] == reference:
                        link["excerpt"] = marker
        if version.shared != before:
            shared_item = any(e["id"] == reference for req in version.shared["requirements"] for e in req["evidence"])
            record_event(handoff, actor, "retention.shared_restricted", version_ref=version.reference,
                         item_id=reference if shared_item else "")
            version.exports.filter(restricted_at__isnull=True).update(restricted_at=now)
        elif source_in_version:
            record_event(handoff, actor, "retention.capture_restricted", version_ref=version.reference, item_id=reference)
        version.save(update_fields=["internal", "shared"])

    handoffs = handoff.workspace.handoffs.filter(pk=handoff.pk)
    revisions = SourceRevision.objects.filter(source__handoff=handoff)
    related_text = [
        (handoffs, ("crm_context", "customer_contact")),
        (Conflict.objects.filter(requirement__handoff=handoff), ("disputed_claim", "resolution", "parties")),
        (revisions, (*SOURCE_FIELDS, "title", "source_version", "locator", "origin")),
        (ReviewDecision.objects.filter(version__handoff=handoff), ("reason",)),
        (DeliveryReceipt.objects.filter(export__version__handoff=handoff), ("destination",)),
        (handoff.events.all(), ("reason",)),
    ]
    if include_shared:
        related_text.extend([
            (handoffs, ("opportunity", "crm_reference", "outcome", "go_live")),
            (handoff.requirements.all(), ("title", "rationale")),
            (handoff.criteria.all(), ("title", "conditions", "procedure", "pass_rule")),
            (ScopeNote.objects.filter(requirement__handoff=handoff), ("description", "consequence", "action", "due_point")),
            (PocDisposition.objects.filter(revision__source__handoff=handoff), ("limitation", "exclusion")),
            (revisions, ("published_excerpt",)),
            (ChangeRequest.objects.filter(predecessor__handoff=handoff), ("rationale", "impact")),
        ])
    if terms:
        for rows, field_names in related_text:
            scrub_rows(rows, field_names, terms, marker)
    advance_draft(handoff, handoff.revision)
    record_event(handoff, actor, "retention.shared_removed" if include_shared else "retention.raw_removed", item_id=reference)
