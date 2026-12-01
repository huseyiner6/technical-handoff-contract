from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.db import IntegrityError, close_old_connections, connection, connections
from django.test import TransactionTestCase
from django.urls import reverse

from handoff.models import ChangeRequest, ContractVersion
from .review_workflow import ReviewWorkflow


class AmendmentTests(ReviewWorkflow, TransactionTestCase):
    def setUp(self):
        self.make_ready_deal()
        self.author = self.session(self.maya)
        self.v1 = self.freeze()
        self.guest = self.session(self.priya)
        self.original_invite = self.approve(self.v1)
        self.assertEqual(self.guest.post(self.original_invite, {"action": "acknowledge"}).status_code, 302)
        self.v1.refresh_from_db()
        self.deal.refresh_from_db()

    def request_data(self):
        return {"expected_revision": self.deal.revision, "affected_ids": ["R-17", "AC-17"],
                "rationale": "Cedar requests a larger nightly batch.", "impact": "Allow 2,000 invoices at the same deadline."}

    def start(self):
        self.assertEqual(self.author.post(self.route("start_amendment", self.v1.pk), self.request_data()).status_code, 302)
        self.deal.refresh_from_db()

    def competing_posts(self, requests):
        barrier = Barrier(len(requests))

        def send(request):
            client, url, data = request
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                response = client.post(url, data)
                return response.status_code, response.content.decode()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(requests)) as pool:
            return list(pool.map(send, requests))

    def test_competing_change_requests_editor_forms_and_repeated_decisions(self):
        amend = self.route("start_amendment", self.v1.pk)
        other_author = self.session(self.maya)
        self.assertEqual(self.session(self.priya).get(amend).status_code, 404)
        self.assertEqual(self.session(self.pm).post(amend, self.request_data()).status_code, 403)
        self.assertEqual(self.session(self.robin).post(amend, self.request_data()).status_code, 404)
        self.assertEqual(self.author.post(amend, {**self.request_data(), "affected_ids": ["R-999"]}).status_code, 200)
        self.assertFalse(ChangeRequest.objects.exists())
        results = self.competing_posts([(self.author, amend, self.request_data()), (other_author, amend, self.request_data())])
        self.assertEqual(sorted(code for code, _ in results), [302, 409])
        self.assertIn("Reload current record", next(body for code, body in results if code == 409))
        change = ChangeRequest.objects.get(predecessor=self.v1)
        self.assertEqual((change.requester_id, change.affected_ids), (self.maya.user_id, ["R-17", "AC-17"]))

        self.deal.refresh_from_db()
        workspace = reverse("workspace", args=[self.deal.workspace_id])
        listing = self.author.get(workspace)
        self.assertContains(listing, "Amendment draft · v2")
        self.assertContains(listing, "Current baseline · v1")
        edit = self.route("scope_edit", "criterion", self.ac.pk)
        data = {"expected_revision": self.deal.revision, "title": self.ac.title, "conditions": "Stage 2,000 invoices",
                "procedure": self.ac.procedure, "owner": self.ac.owner_id}
        responses = self.competing_posts([(self.author, edit, {**data, "pass_rule": "2,000 reconciled once"}),
                                          (other_author, edit, {**data, "pass_rule": "2,000 reconciled by 02:00"})])
        self.assertEqual(sorted(code for code, _ in responses), [302, 409])
        self.ac.refresh_from_db()
        winner = 0 if responses[0][0] == 302 else 1
        self.assertEqual(self.ac.pass_rule, ["2,000 reconciled once", "2,000 reconciled by 02:00"][winner])
        self.assertIn("Reopen current revision", responses[1 - winner][1])

        v2 = self.freeze()
        self.assertEqual(v2.parent_id, self.v1.pk)
        late_edit = self.author.post(edit, {**data, "pass_rule": "After freeze"})
        self.assertContains(late_edit, "Reload current record", status_code=409)
        self.assertEqual(self.deal.versions.filter(state__in=ContractVersion.ACTIVE).count(), 1)
        detail = self.route("version_detail", v2.pk)
        leads = [self.session(self.daniel) for _ in range(2)]
        self.assertEqual([code for code, _ in self.competing_posts([(c, detail, {"action": "approve"}) for c in leads])], [302, 302])
        self.assertEqual(v2.invitations.filter(member=self.priya).count(), 1)
        stale_withdrawal = self.author.post(detail, {"action": "withdraw", "expected_state": "internal", "reason": "Old tab"})
        self.assertContains(stale_withdrawal, "Reload current record", status_code=409)
        self.assertEqual(leads[0].post(detail, {"action": "changes", "item_id": "R-17", "reason": "Old tab"}).status_code, 409)
        self.assertEqual(self.deal.versions.get(state="accepted"), self.v1)
        ack = self.invited(v2, self.priya)
        guests = [self.session(self.priya) for _ in range(2)]
        self.assertEqual([code for code, _ in self.competing_posts([(c, ack, {"action": "acknowledge"}) for c in guests])], [302, 302])
        first_receipt = v2.decisions.get(action="acknowledge")
        self.assertEqual(self.guest.post(ack, {"action": "acknowledge"}).status_code, 302)
        self.assertEqual(v2.decisions.get(action="acknowledge").pk, first_receipt.pk)
        self.deal.refresh_from_db()
        self.assertEqual(self.deal.current_version_id, v2.pk)
        self.assertEqual(self.deal.versions.get(state="accepted").pk, v2.pk)
        self.assertEqual(v2.decisions.count(), 2)
        self.assertEqual(self.deal.events.filter(action="version.accepted", version_ref="v2").count(), 1)
        self.assertEqual(self.deal.events.filter(action="version.superseded", version_ref="v1").count(), 1)
        self.assertEqual(self.v1.decisions.count(), 2)
        self.assertContains(self.author.get(workspace), "Current baseline · v2")
        self.assertContains(self.guest.get(self.original_invite), "v1 · Superseded")
        self.assertEqual(self.author.post(amend, self.request_data()).status_code, 409)

    def test_returned_amendment_reuses_request_and_predecessor_for_fresh_decisions(self):
        self.start()
        v2 = self.freeze()
        retired_link = self.approve(v2)
        self.assertEqual(self.guest.post(retired_link, {"action": "changes", "item_id": "AC-17",
                         "reason": "State the operating conditions."}).status_code, 302)
        self.deal.refresh_from_db()
        self.assertTrue(self.deal.draft_open)
        self.assertEqual(self.deal.current_version_id, self.v1.pk)
        self.assertEqual(self.author.post(self.route("start_amendment", self.v1.pk), self.request_data()).status_code, 409)
        v3 = self.freeze()
        self.assertEqual(v3.parent_id, self.v1.pk)
        self.assertContains(self.author.get(self.route("version_detail", v3.pk)), "Changes from v1")
        self.assertFalse(v3.decisions.exists())
        self.assertEqual(self.guest.post(retired_link, {"action": "acknowledge"}).status_code, 410)
        self.assertEqual(self.guest.post(self.approve(v3), {"action": "acknowledge"}).status_code, 302)
        self.assertEqual(self.deal.versions.get(state="accepted"), v3)
        self.assertEqual(ChangeRequest.objects.count(), 1)

    def test_database_failure_during_final_event_rolls_back_both_versions_pointer_and_receipt(self):
        self.start()
        candidate = self.freeze()
        ack = self.approve(candidate)
        with connection.cursor() as cursor:
            cursor.execute("""CREATE TRIGGER interrupt_acceptance BEFORE INSERT ON handoff_auditevent
                              WHEN NEW.action = 'version.accepted'
                              BEGIN SELECT RAISE(ABORT, 'interrupted acceptance'); END""")
        try:
            with self.assertRaisesMessage(IntegrityError, "interrupted acceptance"):
                self.guest.post(ack, {"action": "acknowledge"})
        finally:
            with connection.cursor() as cursor:
                cursor.execute("DROP TRIGGER interrupt_acceptance")
        self.deal.refresh_from_db()
        candidate.refresh_from_db()
        self.assertEqual(self.deal.current_version_id, self.v1.pk)
        self.assertEqual(self.deal.versions.get(state="accepted"), self.v1)
        self.assertEqual(candidate.state, "customer")
        self.assertEqual(list(candidate.decisions.values_list("action", flat=True)), ["approve"])
        self.assertFalse(self.deal.events.filter(action="version.superseded").exists())
        self.assertContains(self.guest.get(ack), "Acknowledge v2 in full")
        self.assertEqual(self.guest.post(ack, {"action": "acknowledge"}).status_code, 302)
        self.assertEqual(self.deal.versions.get(state="accepted"), candidate)

    def test_added_removed_modified_values_and_private_changes_follow_projection(self):
        self.start()
        forms = self.author
        def write(route, data):
            self.deal.refresh_from_db()
            self.assertEqual(forms.post(route, {"expected_revision": self.deal.revision, **data}).status_code, 302)

        old_exclusion = self.req.notes.get(kind="exclusion")
        old_id = old_exclusion.item_id
        write(self.route("scope_remove", "note", old_exclusion.pk), {})
        write(self.route("scope_add", self.req.pk, "note"), {"kind": "exclusion", "status": "recorded",
                                                           "description": "Ad-hoc replays are excluded."})
        write(self.route("scope_edit", "note", self.note.pk), {"kind": self.note.kind, "status": self.note.status,
              "description": self.note.description, "owner": self.daniel.pk, "action": "Prepare 2,000 invoices",
              "due_point": "Before verification", "consequence": self.note.consequence})
        write(self.route("evidence_revise", self.source.pk), {"title": "PRIVATE updated proposal", "kind": "quote",
              "origin": "Northline", "locator": "page 2", "private_excerpt": "PRIVATE vendor estimate",
              "external_url": "https://private.example.invalid/new"})
        draft_preview = forms.get(self.route("draft_preview"))
        self.assertContains(draft_preview, f"Removed · {old_id}")
        self.assertContains(draft_preview, "No streaming sync")
        self.assertContains(draft_preview, "Ad-hoc replays are excluded.")
        self.assertNotContains(draft_preview, "PRIVATE vendor estimate")
        v2 = self.freeze()
        internal = self.session(self.daniel).get(self.route("version_detail", v2.pk))
        self.assertContains(internal, "Internal source revision")
        self.assertContains(internal, "PRIVATE vendor estimate")
        guest = self.guest.get(self.approve(v2))
        self.assertEqual(guest.context["changes"], draft_preview.context["changes"])
        rows = guest.context["changes"]
        self.assertEqual({row["status"] for row in rows}, {"Added", "Removed", "Modified"})
        owner = next(row for row in rows if row["item_id"] == self.note.item_id)
        self.assertIn({"label": "Owner", "old": self.priya.display_name, "new": self.daniel.display_name}, owner["fields"])
        for secret in ("PRIVATE", "private.example.invalid", self.capture.private_excerpt):
            self.assertNotIn(secret.encode(), guest.content)
        self.assertContains(self.guest.get(self.original_invite), "No streaming sync")
        self.assertNotContains(self.guest.get(self.original_invite), "Ad-hoc replays are excluded.")

    def test_removing_requirement_with_criterion_then_adding_scope_never_recycles_stable_ids(self):
        self.start()
        remove = self.route("scope_remove", "requirement", self.req.pk)
        self.assertContains(self.author.get(remove), "also removes its criteria")
        self.assertEqual(self.author.post(remove, {"expected_revision": self.deal.revision}).status_code, 302)
        self.deal.refresh_from_db()
        self.assertEqual(self.author.post(self.route("requirement_add"), {"expected_revision": self.deal.revision,
                         "title": "Replacement", "decision": "in", "owner": self.maya.pk, "rationale": "New scope."}).status_code, 302)
        req = self.deal.requirements.get()
        self.assertEqual(req.item_id, "R-18")
        self.deal.refresh_from_db()
        self.assertEqual(self.author.post(self.route("scope_add", req.pk, "criterion"), {"expected_revision": self.deal.revision,
                        "title": "New criterion"}).status_code, 302)
        self.assertEqual(req.criteria.get().item_id, "AC-18")
        preview = self.author.get(self.route("draft_preview"))
        for expected in ["Removed · R-17", "Removed · AC-17", "Added · R-18", "Added · AC-18"]:
            self.assertContains(preview, expected)
        self.assertContains(self.guest.get(self.original_invite), "AC-17")
