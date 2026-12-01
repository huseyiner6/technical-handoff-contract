from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .models import AuditEvent, Handoff, SourceRevision


class StaleDraft(Exception):
    def __init__(self, current):
        self.current = current
        super().__init__(f"Another edit was saved. The current draft revision is {current}. Reopen the form to review it.")


def advance_draft(handoff, expected):
    """Call inside the same atomic transaction as content writes and their audit event."""
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("Draft changes require a transaction.")
    changed = Handoff.objects.filter(pk=handoff.pk, revision=expected).update(
        revision=F("revision") + 1, updated_at=timezone.now()
    )
    if not changed:
        raise StaleDraft(Handoff.objects.values_list("revision", flat=True).get(pk=handoff.pk))
    handoff.revision = expected + 1


def record_event(handoff, actor, action, *, item_id="", version_ref="", reason=""):
    if reason and action.startswith("review."):
        captures = SourceRevision.objects.filter(source__handoff=handoff).values_list(
            "private_excerpt", "external_url", "observed", "expected", "criterion"
        )
        for capture in captures:
            for private_text in capture:
                if private_text:
                    reason = reason.replace(private_text, "[Private evidence]")
    return AuditEvent.objects.create(handoff=handoff, actor=actor, action=action, item_id=item_id,
                                     version_ref=version_ref or f"draft-{handoff.revision}", reason=reason)
