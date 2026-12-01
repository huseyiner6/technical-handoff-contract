from django.test import TestCase

from .review_workflow import ReviewWorkflow


class IndependentBlockerTests(ReviewWorkflow, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.make_ready_deal()

    def test_unmapped_poc_and_uncovered_requirement_each_prevent_submission(self):
        author = self.session(self.maya)

        def post(url, data):
            self.deal.refresh_from_db()
            return author.post(url, {"expected_revision": self.deal.revision, **data})

        def blocked_only(item_id, message):
            response = post(self.route("submit_candidate"), {})
            self.assertEqual(response.status_code, 422)
            self.assertEqual([(b.item_id, b.reason) for b in response.context["blockers"]], [(item_id, message)])
            self.assertFalse(self.deal.versions.exists())

        poc = post(self.route("evidence_create"), {
            "category": "poc", "title": "Independent POC", "origin": "Fictional evaluation",
            "locator": "Row 4", "kind": "observation", "private_excerpt": "Customer trial",
            "criterion": "Optional legacy feed", "expected": "Send five sample items",
            "observed": "Five samples received", "result": "passed",
        })
        self.assertEqual(poc.status_code, 302)
        revision = self.deal.sources.get(category="poc").revisions.get()
        blocked_only(f"POC-{revision.pk}", "Map this POC to an acceptance criterion or explain its exclusion.")
        self.assertEqual(post(self.route("poc_edit", revision.pk), {"exclusion": "Cedar retired the optional legacy feed."}).status_code, 302)

        new = post(self.route("requirement_add"), {
            "title": "Reconcile invoice currency", "decision": "in", "owner": self.maya.pk,
            "rationale": "Currency totals must reconcile.", "supports": self.capture.pk,
        })
        self.assertEqual(new.status_code, 302)
        req = self.deal.requirements.get(title="Reconcile invoice currency")
        blocked_only(req.item_id, "Add a measurable acceptance criterion.")
        added = post(self.route("scope_add", req.pk, "criterion"), {
            "title": "Currency totals", "conditions": "Stage two currencies", "procedure": "Compare ledger totals",
            "pass_rule": "Both totals match to the cent", "owner": self.daniel.pk,
        })
        self.assertEqual(added.status_code, 302)
        self.assertEqual(post(self.route("submit_candidate"), {}).status_code, 302)
        self.assertEqual(self.deal.versions.get().state, "internal")
