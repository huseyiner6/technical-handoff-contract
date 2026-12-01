from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

from handoff.models import Handoff, Membership
from .test_phase01_foundation import seed


class ReviewWorkflow:
    @classmethod
    def make_ready_deal(cls):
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
