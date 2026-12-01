from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from handoff.models import ContractVersion, Handoff, Membership, ReviewDecision
from .test_phase01_foundation import seed


class FrozenReviewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed()
        seeded = Handoff.objects.get(fixture_key="cedar-invoice")
        cls.deal = Handoff.objects.create(workspace=seeded.workspace, account=seeded.account, owner=seeded.owner,
                          lead=seeded.lead, customer_reviewer=seeded.customer_reviewer, opportunity="Separate warehouse deal",
                          crm_reference="https://private.example.invalid/crm", crm_context="PRIVATE commercial notes",
                          outcome="Receive nightly invoices", go_live="Go live after reconciliation.")
        cls.maya, cls.daniel, cls.priya = cls.deal.owner, cls.deal.lead, cls.deal.customer_reviewer
        cls.robin = Membership.objects.get(user__username="demo.robin")
        def member(username, role, guest=False, admin=False):
            return Membership.objects.create(workspace=cls.deal.workspace, user=get_user_model().objects.create_user(username),
                      role=role, account=cls.deal.account if guest else None, is_admin=admin)
        cls.viewer = member("casey", "viewer", guest=True)
        cls.new_customer = member("replacement", "customer", guest=True)
        cls.pm = member("assigned-admin", "pm", admin=True)
        cls.deal.viewers.add(cls.viewer)
        cls.deal.contributors.add(cls.pm)
        cls.source = cls.deal.sources.create(category="proposal")
        cls.capture = cls.source.revisions.create(number=1, title="PRIVATE proposal", kind="quote", locator="page 1",
                       private_excerpt="Vendor margin is private", external_url="https://private.example.invalid/evidence",
                       published_excerpt="Up to 500 invoices", author=cls.maya.user)
        cls.req = cls.deal.requirements.create(number=17, title="Nightly export", decision="in", rationale="Agreed cadence",
                                               owner=cls.maya)
        cls.req.evidence.create(revision=cls.capture, relation="supports")
        cls.ac = cls.req.criteria.create(handoff=cls.deal, number=17, title="Reconciliation", conditions="Stage 500",
                                         procedure="Compare IDs", pass_rule="Exactly once", owner=cls.daniel)
        cls.deal.go_live_criteria.add(cls.ac)
        cls.note = cls.req.notes.create(kind="dependency", status="open", description="Representative data",
                                        consequence="Verification waits", owner=cls.priya, action="Supply data", due_point="Before UAT")
        cls.deal.go_live_dependencies.add(cls.note)
        cls.req.notes.create(kind="exclusion", description="No streaming sync")

    def session(self, member):
        client = Client()
        client.force_login(member.user)
        return client

    def route(self, name, *args):
        return reverse(name, args=[self.deal.workspace_id, self.deal.pk, *args])

    def freeze(self):
        self.deal.refresh_from_db()
        response = self.session(self.maya).post(self.route("submit_candidate"), {"expected_revision": self.deal.revision})
        self.assertEqual(response.status_code, 302)
        return self.deal.versions.first()

    def approve(self, v):
        response = self.session(self.daniel).post(self.route("version_detail", v.pk), {"action": "approve"})
        self.assertEqual(response.status_code, 302)
        v.refresh_from_db()
        return self.invited(v, self.priya)

    def invited(self, v, member):
        invitation = v.invitations.filter(member=member, revoked_at__isnull=True).get()
        return self.route("invited_version", v.pk, invitation.token)

    def test_submission_revalidates_current_revision_returns_item_links_and_rejects_stale_or_unauthorized_writes(self):
        self.ac.pass_rule = ""
        self.ac.save()
        url = self.route("submit_candidate")
        owner = self.session(self.maya)
        self.assertEqual(self.session(self.pm).post(url, {"expected_revision": self.deal.revision}).status_code, 403)
        self.assertEqual(self.session(self.robin).post(url, {"expected_revision": self.deal.revision}).status_code, 404)
        response = owner.post(url, {"expected_revision": self.deal.revision})
        self.assertContains(response, "AC-17", status_code=422)
        self.assertContains(response, self.route("scope_edit", "criterion", self.ac.pk) + "#id_pass_rule", status_code=422)
        self.assertEqual(self.deal.versions.count(), 0)
        self.ac.pass_rule = "Every copy matches."
        self.ac.save()
        v = self.freeze()
        self.assertEqual(owner.post(url, {"expected_revision": v.draft_revision}).status_code, 409)
        self.assertEqual(self.deal.versions.count(), 1)
        self.assertEqual(owner.post(self.route("scope_edit", "criterion", self.ac.pk), {"pass_rule": "Bypass"}).status_code, 403)
        self.ac.refresh_from_db()
        self.assertEqual(self.ac.pass_rule, "Every copy matches.")

    def test_frozen_projection_matches_preview_and_models_post_freeze_source_revision(self):
        author = self.session(self.maya)
        preview = author.get(self.route("draft_preview")).context["shared"]
        v = self.freeze()
        self.assertEqual(preview, v.shared)
        self.assertEqual(author.get(self.route("version_preview", v.pk)).context["shared"], preview)
        self.deal.refresh_from_db()
        response = author.post(self.route("evidence_revise", self.source.pk), {
            "expected_revision": self.deal.revision, "title": "New proposal", "kind": "quote", "origin": "Vendor",
            "locator": "page 2", "private_excerpt": "A newer proposal", "published_excerpt": "Up to 2,000 invoices",
        })
        self.assertEqual(response.status_code, 302)
        v.refresh_from_db()
        self.assertEqual(v.shared, preview)
        self.assertEqual(len(v.internal["sources"]), 1)
        internal = self.session(self.daniel).get(self.route("version_detail", v.pk))
        self.assertContains(internal, self.capture.private_excerpt)
        self.assertNotContains(internal, "Up to 2,000")
        guest = self.session(self.priya).get(self.approve(v))
        self.assertEqual(guest.context["shared"], preview)
        self.assertIsNone(guest.context["private"])

    def test_current_guest_assignment_scoped_queue_and_private_routes_never_return_internal_text(self):
        v = self.freeze()
        private = self.route("version_detail", v.pk)
        priya = self.session(self.priya)
        self.assertEqual(priya.get(private).status_code, 404)
        url = self.approve(v)
        workspace = reverse("workspace", args=[self.deal.workspace_id])
        queue = reverse("review_queue", args=[self.deal.workspace_id])
        response = priya.get(url)
        self.assertEqual(response.status_code, 200)
        for expected in ["No streaming sync", "Supply data", "Before UAT", "Verification waits", "Exactly once", "Up to 500 invoices"]:
            self.assertContains(response, expected)
        for path in [url, workspace, queue, workspace + "?q=private", self.route("handoff_detail"), self.route("scope_matrix"),
                     self.route("readiness"), self.route("draft_preview"), self.route("version_preview", v.pk),
                     self.route("evidence_detail", self.source.pk, self.capture.pk), self.route("handoff_edit")]:
            with self.subTest(path=path.split("/invitations/")[0]):
                res = priya.get(path)
                for secret in [self.capture.private_excerpt, self.capture.external_url, self.capture.title, self.deal.crm_context,
                               self.deal.crm_reference]:
                    self.assertNotIn(secret.encode(), res.content)
        self.assertContains(priya.get(queue), url)
        for other in [self.robin, self.new_customer, self.viewer]:
            self.assertEqual(self.session(other).get(url).status_code, 404)
        wrong_handoff = Handoff.objects.get(fixture_key="cedar-invoice")
        swapped = reverse("invited_version", args=[self.deal.workspace_id, wrong_handoff.pk, v.pk, v.invitations.get(member=self.priya).token])
        self.assertEqual(priya.get(swapped).status_code, 404)
        self.assertEqual(self.session(self.robin).get(private).status_code, 404)
        self.assertEqual(self.session(self.pm).post(private, {"action": "approve"}).status_code, 403)
        viewer = self.session(self.viewer)
        view_url = self.invited(v, self.viewer)
        self.assertNotContains(viewer.get(view_url), "Acknowledge v1 in full")
        for action in ["acknowledge", "changes", "approve", "withdraw"]:
            self.assertEqual(viewer.post(view_url, {"action": action, "reason": "x", "item_id": "R-17"}).status_code, 403)
        self.deal.viewers.remove(self.viewer)
        self.assertEqual(viewer.get(view_url).status_code, 410)
        self.assertEqual(v.decisions.count(), 1)
        self.assertIsNone(self.deal.current_version_id)

    def test_expiry_revocation_and_same_reviewer_reinvitation_check_existing_session_on_every_request(self):
        v = self.freeze()
        original = self.approve(v)
        guest = self.session(self.priya)
        admin = self.session(self.maya)
        manage = self.route("manage_invitation", v.pk, self.priya.pk)
        invitation = v.invitations.get(member=self.priya)
        invitation.expires_at = timezone.now() - timedelta(seconds=1)
        invitation.save(update_fields=["expires_at"])
        for method in (guest.get, guest.post):
            self.assertEqual(method(original, {"action": "acknowledge"}).status_code, 410)
        self.assertEqual(admin.post(manage, {"action": "issue"}).status_code, 302)
        second = self.invited(v, self.priya)
        self.assertNotEqual(original, second)
        self.assertEqual(guest.get(second).status_code, 200)
        self.assertEqual(admin.post(manage, {"action": "revoke"}).status_code, 302)
        self.assertEqual(guest.get(second).status_code, 410)
        self.assertEqual(guest.post(second, {"action": "acknowledge"}).status_code, 410)
        self.assertNotContains(guest.get(reverse("review_queue", args=[self.deal.workspace_id])), self.deal.opportunity)
        self.assertEqual(admin.post(manage, {"action": "issue"}).status_code, 302)
        current = self.invited(v, self.priya)
        self.assertEqual(guest.post(original, {"action": "acknowledge"}).status_code, 410)
        self.assertEqual(guest.post(current, {"action": "approve"}).status_code, 403)
        self.assertEqual(guest.post(current, {"action": "acknowledge"}).status_code, 302)
        self.assertEqual(guest.post(current, {"action": "acknowledge"}).status_code, 302)
        self.deal.refresh_from_db()
        self.assertEqual(self.deal.current_version, v)
        self.assertEqual(v.decisions.count(), 2)
        self.assertEqual(self.deal.events.filter(action="version.accepted").count(), 1)
        self.assertEqual(set(v.decisions.values_list("actor_id", flat=True)), {self.daniel.user_id, self.priya.user_id})

    def test_item_return_requires_reason_and_new_candidate_requires_both_reviewers(self):
        v = self.freeze()
        url = self.approve(v)
        guest = self.session(self.priya)
        for item, reason in [("AC-17", "  "), ("R-9999", "Please change")]:
            self.assertEqual(guest.post(url, {"action": "changes", "item_id": item, "reason": reason}).status_code, 400)
        self.assertEqual(guest.post(url, {"action": "changes", "item_id": "AC-17", "reason": "Confirm duplicate handling"}).status_code, 302)
        self.assertEqual(v.decisions.get(action="changes").reason, "Confirm duplicate handling")
        self.assertEqual(v.decisions.get(action="changes").item_id, "AC-17")
        self.assertEqual(guest.post(url, {"action": "acknowledge"}).status_code, 410)
        next_version = self.freeze()
        self.assertEqual(next_version.state, ContractVersion.State.INTERNAL)
        self.assertEqual(next_version.decisions.count(), 0)
        self.assertEqual(guest.get(self.route("version_detail", next_version.pk)).status_code, 404)
        self.assertEqual(self.session(self.daniel).post(self.route("version_detail", v.pk), {"action": "approve"}).status_code, 409)
        new_link = self.approve(next_version)
        self.assertEqual(guest.post(url, {"action": "acknowledge"}).status_code, 410)
        self.assertEqual(guest.post(new_link, {"action": "acknowledge"}).status_code, 302)
        self.assertEqual(self.deal.versions.get(state="accepted"), next_version)
        self.assertEqual(self.deal.versions.get(state="changes"), v)

    def test_internal_return_withdrawal_reassignment_and_membership_demotion_retire_the_exact_candidate(self):
        v = self.freeze()
        owner = self.session(self.maya)
        lead = self.session(self.daniel)
        self.assertEqual(lead.post(self.route("version_detail", v.pk), {
            "action": "changes", "item_id": "R-17", "reason": "Confirm the delivery owner.",
        }).status_code, 302)
        v = self.freeze()
        v_url = self.route("version_detail", v.pk)
        self.assertEqual(owner.post(v_url, {"action": "withdraw", "reason": "Update scope."}).status_code, 302)
        v = self.freeze()
        old_link = self.approve(v)
        self.deal.refresh_from_db()
        response = owner.post(self.route("handoff_edit"), {"expected_revision": self.deal.revision, "lead": self.daniel.pk,
                              "customer_reviewer": self.new_customer.pk, "reason": "Cedar appointed a new technical owner."})
        self.assertEqual(response.status_code, 302)
        v.refresh_from_db()
        self.assertEqual(v.state, "withdrawn")
        self.assertEqual(self.session(self.priya).get(old_link).status_code, 410)
        successor = self.freeze()
        self.assertEqual(successor.customer, self.new_customer)
        self.assertFalse(successor.decisions.exists())
        self.assertEqual(successor.state, "internal")
        demote = reverse("member_edit", args=[self.deal.workspace_id, self.daniel.pk])
        self.assertEqual(owner.post(demote, {"role": "pm", "account": ""}).status_code, 302)
        successor.refresh_from_db()
        self.assertEqual(successor.state, "withdrawn")
        self.assertFalse(self.deal.versions.filter(state__in=ContractVersion.ACTIVE).exists())

