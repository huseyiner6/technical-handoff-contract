from django.test import TestCase
from django.urls import reverse

from handoff.models import Handoff, Membership, Requirement, ScopeNote, SourceRevision
from handoff.readiness import validate_draft
from .test_phase01_foundation import seed


class ScopeServerTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed()
        cls.deal = Handoff.objects.get(fixture_key="cedar-invoice")
        cls.req = cls.deal.requirements.get(number=17)
        cls.poc = cls.deal.sources.get(category="poc").revisions.get()
        cls.transcript = cls.deal.sources.get(category="discovery").revisions.get()
        cls.sow = cls.deal.sources.get(category="sow").revisions.first()
        cls.robin = Membership.objects.get(user__username="demo.robin")

    def setUp(self):
        self.client.force_login(self.deal.owner.user)

    def url(self, name, *args):
        return reverse(name, args=[self.deal.workspace_id, self.deal.pk, *args])

    def save(self, url, data, status=302):
        self.deal.refresh_from_db()
        response = self.client.post(url, {"expected_revision": self.deal.revision, **data})
        self.assertEqual(response.status_code, status, getattr(response, "context_data", ""))
        return response

    def reasons(self, item):
        self.deal.refresh_from_db()
        return {b.fix_url.rsplit("#id_", 1)[-1] for b in validate_draft(self.deal) if b.item_id == item}

    def test_working_conflicts_keep_statement_order_and_exact_pinned_revisions_by_role(self):
        source_revisions = [self.transcript, self.sow]
        additional = self.req.conflicts.create(first=self.sow, second=self.transcript,
                                               disputed_claim="Which agreement sets the cutoff?")
        self.req.conflicts.create(first=self.sow, second=self.transcript, material=False,
                                  disputed_claim="Confirm the meeting agenda.")
        scope = self.url("scope_matrix")
        result = self.client.get(scope)
        cases = result.context["material_conflicts"]
        self.assertEqual(len(cases), 2)
        self.assertEqual(cases[0].statements, list(zip(source_revisions, ("Contradicts", "Supports"))))
        self.assertEqual(cases[1].pk, additional.pk)
        self.assertEqual(cases[1].statements, list(zip(reversed(source_revisions), ("Supports", "Contradicts"))))
        self.assertContains(result, 'class="btn conflict-action"', count=2)
        self.client.force_login(self.deal.lead.user)
        result = self.client.get(scope)
        self.assertContains(result, self.transcript.private_excerpt)
        self.assertNotContains(result, 'class="btn conflict-action"')
        self.client.force_login(self.deal.customer_reviewer.user)
        denied = self.client.get(scope)
        self.assertNotContains(denied, self.transcript.private_excerpt, status_code=404)

    def test_contributor_sees_assignment_blockers_without_broken_form_links(self):
        from django.contrib.auth import get_user_model
        member = Membership.objects.create(workspace=self.deal.workspace, role=Membership.Role.AE,
                                           user=get_user_model().objects.create_user("assigned-ae"))
        draft = Handoff.objects.create(workspace=self.deal.workspace, owner=self.deal.owner)
        draft.contributors.add(member)
        self.client.force_login(member.user)
        args = [draft.workspace_id, draft.pk]
        response = self.client.get(reverse("readiness", args=args))
        deal_edit = reverse("handoff_edit", args=args)
        self.assertContains(response, "Complete customer account.")
        self.assertNotContains(response, deal_edit + "#id_account")
        self.assertContains(response, deal_edit + "#id_opportunity")

    def test_partial_handoff_blockers_name_owners_reviewer_outcome_scope_and_go_live(self):
        draft = Handoff.objects.create(workspace=self.deal.workspace, owner=self.deal.owner, opportunity="New evaluation")
        draft.contributors.add(self.deal.owner)
        response = self.client.get(reverse("readiness", args=[draft.workspace_id, draft.pk]))
        fields = {b.fix_url.rsplit("#id_", 1)[-1] for b in response.context["blockers"]}
        self.assertTrue({"account", "lead", "customer_reviewer", "customer_contact", "outcome", "go_live", "title"} <= fields)
        draft.owner = None
        draft.save()
        self.assertIn("owner", {b.fix_url.rsplit("#id_", 1)[-1] for b in validate_draft(draft)})
        draft.lead = self.deal.lead
        draft.account = self.deal.account
        draft.customer_reviewer = self.deal.customer_reviewer
        draft.save()
        draft.customer_reviewer.user.is_active = False
        draft.customer_reviewer.user.save()
        self.assertTrue(any(b.fix_url.endswith("#id_customer_reviewer") for b in validate_draft(draft)))

    def test_in_scope_criterion_owner_fields_and_missing_source_clear_independently(self):
        self.save(self.url("requirement_add"), {"title": "Reporting", "decision": "in"})
        req = self.deal.requirements.get(title="Reporting")
        self.assertEqual(self.reasons(req.item_id), {"owner", "rationale", "supports", "title"})
        self.save(self.url("scope_edit", "requirement", req.pk), {
            "title": req.title, "decision": "in", "owner": self.deal.owner_id, "rationale": "Requested by Cedar.",
            "qualifies": self.transcript.pk,
        })
        self.assertEqual(self.reasons(req.item_id), {"title"})
        self.save(self.url("scope_add", req.pk, "criterion"), {"title": "Verify reporting"})
        ac = req.criteria.get()
        self.assertFalse(self.reasons(req.item_id))
        self.assertEqual(self.reasons(ac.item_id), {"owner", "conditions", "pass_rule", "procedure"})
        self.save(self.url("scope_edit", "criterion", ac.pk), {
            "title": "Verify reporting", "conditions": "Stage ten reports.", "procedure": "Count returned IDs.",
            "pass_rule": "Exactly ten unique IDs are returned.", "owner": self.deal.lead_id,
        })
        self.assertFalse(self.reasons(ac.item_id))
        self.assertEqual(self.transcript.requirement_links.count(), 2)

    def test_flag_opposing_revisions_and_preserve_both_after_dated_authorized_clarification(self):
        form_url = self.url("scope_add", self.req.pk, "conflict")
        conflict_data = {"first": self.transcript.pk, "second": self.sow.pk, "disputed_claim": "Which cadence applies?",
                         "material": "on", "commercial": "on"}
        self.assertContains(self.save(form_url, {**conflict_data, "second": self.transcript.pk}, 200), "two different")
        self.save(form_url, conflict_data)
        issue = self.req.conflicts.get(disputed_claim="Which cadence applies?")
        self.assertEqual(self.reasons(issue.item_id), {"resolution"})
        resolve = self.url("scope_edit", "conflict", issue.pk)
        data = {"resolution": "Nightly.", "parties": "Priya and Northline commercial owner", "resolved_on": "2026-04-14"}
        self.assertContains(self.save(resolve, {**data, "basis": self.sow.pk}, 200), "Select a captured clarification")
        post = self.save(self.url("evidence_create"), {
            "category": "clarification", "title": "Joint clarification", "origin": "Authorized parties",
            "locator": "Decision 1", "private_excerpt": "Private signed text.", "published_excerpt": "Nightly.",
            "kind": "quote",
        })
        clarification = SourceRevision.objects.get(title="Joint clarification")
        self.assertIn(f"/{clarification.pk}/", post.url)
        self.save(resolve, {**data, "basis": clarification.pk, "material": "", "second": self.transcript.pk})
        issue.refresh_from_db()
        self.assertEqual((issue.first_id, issue.second_id, issue.recorded_by, issue.material),
                         (self.transcript.pk, self.sow.pk, self.deal.owner.user, True))
        self.assertFalse(self.reasons(issue.item_id))
        self.assertContains(self.save(self.url("scope_edit", "requirement", self.req.pk), {
            "title": "Invoices", "decision": "out", "contradicts": self.transcript.pk,
        }, 200), "Retain both references")
        self.assertEqual(self.req.evidence.count(), 3)

    def test_every_poc_capture_needs_disposition_and_a_narrower_commitment_records_limitation(self):
        req = self.req
        req.decision = Requirement.Decision.IN
        req.save()
        self.save(self.url("scope_add", req.pk, "criterion"), {"title": "Count invoices"})
        ac = req.criteria.get()
        for number, status in enumerate(("partial", "failed", "untested", "passed"), 2):
            rev = SourceRevision.objects.create(source=self.poc.source, number=number, title="Another test", origin="Lab",
                                               locator=f"Row {number}", kind="observation", private_excerpt="Observed",
                                               criterion="Run export", expected="500", observed="Result", result=status, author=self.deal.owner.user)
            url = self.url("poc_edit", rev.pk)
            item = f"POC-{rev.pk}"
            self.assertEqual(self.reasons(item), {"criterion"})
            if status in ("partial", "failed"):
                self.assertContains(self.save(url, {"criterion": ac.pk}, 200), "Describe the limitation")
                self.save(url, {"criterion": ac.pk, "limitation": "The POC covered one nightly run only."})
            else:
                self.save(url, {"exclusion": "Excluded from the signed delivery workflow."})
            self.assertFalse(self.reasons(item))
        self.assertEqual(self.reasons(f"POC-{self.poc.pk}"), {"criterion"})
        self.save(self.url("poc_edit", self.poc.pk), {"criterion": ac.pk})
        req.decision = Requirement.Decision.OUT
        req.save()
        self.assertEqual(self.reasons(f"POC-{self.poc.pk}"), {"criterion"})
        self.save(self.url("poc_edit", self.poc.pk), {"exclusion": "Customer excluded this workflow."})
        self.assertFalse(self.reasons(f"POC-{self.poc.pk}"))

    def test_open_dependency_and_obligation_require_visible_owner_action_due_and_consequence(self):
        for kind in ScopeNote.Kind.values:
            with self.subTest(kind=kind):
                url = self.url("scope_add", self.req.pk, "note")
                status = "open" if kind in ("obligation", "dependency") else "recorded"
                data = {"kind": kind, "description": f"Customer-facing {kind}", "status": status}
                self.save(url, data)
                note = self.req.notes.get(kind=kind)
                fields = self.reasons(note.item_id)
                if kind not in ("obligation", "dependency"):
                    self.assertFalse(fields)
                    continue
                expected = {"owner", "action", "due_point"}
                if kind == "dependency":
                    expected.add("consequence")
                self.assertEqual(fields, expected)
                self.save(self.url("scope_edit", "note", note.pk), {**data, "owner": self.deal.customer_reviewer_id,
                          "action": "Provide invoice data", "due_point": "Before UAT", "consequence": "UAT waits for data."})
                self.assertFalse(self.reasons(note.item_id))
                note.refresh_from_db()
                self.assertEqual(note.status, "open")

    def test_stale_scope_edits_and_tenant_or_handoff_id_substitution_are_denied(self):
        other = Handoff.objects.create(workspace=self.deal.workspace, owner=self.deal.owner)
        other_req = other.requirements.create(title="Other deal", number=17)
        other_source = other.sources.create(category="sow")
        other_rev = other_source.revisions.create(number=1, title="Unrelated", author=self.deal.owner.user)
        url = self.url("requirement_add")
        for bad_data in ({"owner": self.robin.pk}, {"supports": other_rev.pk}):
            invalid = self.save(url, {"title": "Forbidden link", "decision": "in", **bad_data}, 200)
            self.assertContains(invalid, "Select a valid choice")
        self.assertEqual(self.client.get(self.url("scope_edit", "requirement", other_req.pk)).status_code, 404)
        self.assertEqual(self.client.get(self.url("scope_add", other_req.pk, "criterion")).status_code, 404)
        self.assertEqual(self.client.get(self.url("poc_edit", other_rev.pk)).status_code, 404)
        rev = self.deal.revision
        self.save(url, {"title": "Winning edit", "decision": "out"})
        self.assertContains(self.save(url, {"expected_revision": rev, "title": "Losing edit", "decision": "in"}, 409),
                            "current draft revision", status_code=409)
        self.assertFalse(self.deal.requirements.filter(title="Losing edit").exists())
        for member in (self.robin, self.deal.customer_reviewer, self.deal.lead):
            self.client.force_login(member.user)
            self.assertEqual(self.client.get(url).status_code, 403 if member == self.deal.lead else 404)
            if member != self.deal.lead:
                self.assertEqual(self.client.get(self.url("readiness")).status_code, 404)

    def test_upgrading_seeded_evidence_preserves_original_sow_even_after_it_was_revised(self):
        self.req.delete()
        self.deal.outcome = ""
        self.deal.save()
        self.deal.events.filter(action="scope.example.prepared").delete()
        self.sow.source.revisions.create(number=3, title="Later SOW", author=self.deal.owner.user)
        seed()
        seeded = self.deal.requirements.get(number=17)
        self.assertEqual(seeded.conflicts.get().second_id, self.sow.pk)
        self.assertEqual(seeded.evidence.count(), 3)
        seeded.rationale = "Maya's draft decision."
        seeded.save()
        seed()
        seeded.refresh_from_db()
        self.assertEqual(seeded.rationale, "Maya's draft decision.")
        self.assertEqual(self.deal.events.filter(action="scope.example.prepared").count(), 1)
