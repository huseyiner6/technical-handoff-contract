from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from handoff.models import Account, Handoff, Membership, Source, SourceRevision
from .test_phase01_foundation import seed


class DealEvidenceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed()
        cls.deal = Handoff.objects.get(fixture_key="cedar-invoice")
        cls.ws = cls.deal.workspace
        cls.maya, cls.daniel, cls.priya = cls.deal.owner, cls.deal.lead, cls.deal.customer_reviewer
        cls.robin = Membership.objects.get(user__username="demo.robin")
        cls.other = Membership.objects.create(workspace=cls.ws, user=get_user_model().objects.create_user("colleague"),
                                              role="engineer", is_admin=True)

    def setUp(self):
        self.client.force_login(self.maya.user)

    def url(self, name, *args):
        return reverse(name, args=[self.ws.pk, self.deal.pk, *args])

    def capture(self, **fields):
        return {
            "expected_revision": self.deal.revision, "category": "diagram", "title": "Flow diagram",
            "origin": "Architecture review", "locator": "Figure 2", "kind": "observation",
            "private_excerpt": "Private buffer size 50", "published_excerpt": "The export buffers invoices.",
            **fields,
        }

    def test_incomplete_save_reopens_and_searches_only_assigned_deals(self):
        response = self.client.post(reverse("handoff_create", args=[self.ws.pk]),
                                    {"crm_reference": "D-42", "crm_context": "Custom currency"}, follow=True)
        self.assertContains(response, "Missing deal details")
        self.assertContains(response, "Custom currency")
        draft = Handoff.objects.get(crm_reference="D-42")
        self.assertTrue(draft.contributors.filter(pk=self.maya.pk).exists())
        self.assertContains(self.client.get(response.request["PATH_INFO"]), "D-42")
        listing = reverse("workspace", args=[self.ws.pk])
        for query in ["d-42", "cedar retail", "invoice"]:
            result = self.client.get(listing, {"q": query})
            self.assertEqual(len(result.context["drafts"]), 1)
        self.client.force_login(self.other.user)
        self.assertContains(self.client.get(listing, {"q": "D-42"}), "No matching handoffs")
        self.assertEqual(self.client.get(response.request["PATH_INFO"]).status_code, 404)

    def test_assignment_checks_on_raw_pages_writes_search_and_nested_ids(self):
        source = self.deal.sources.first()
        rev = source.revisions.first()
        routes = [
            self.url("handoff_detail"), self.url("handoff_edit"), self.url("evidence_create"),
            self.url("evidence_revise", source.pk), self.url("evidence_detail", source.pk, rev.pk),
        ]
        count = self.deal.events.count()
        for member in [self.priya, self.robin, self.other]:
            self.client.force_login(member.user)
            for url in routes:
                self.assertEqual(self.client.get(url).status_code, 404)
                self.assertEqual(self.client.post(url, self.capture()).status_code, 404)
            listing = reverse("workspace", args=[member.workspace_id])
            self.assertNotContains(self.client.get(listing, {"q": "Cedar"}), self.deal.opportunity)
        self.client.force_login(self.daniel.user)
        self.assertContains(self.client.get(routes[-1]), rev.private_excerpt)
        self.assertEqual(self.client.post(routes[2], self.capture()).status_code, 403)
        self.assertEqual(self.client.get(reverse("handoff_create", args=[self.ws.pk])).status_code, 403)
        self.assertEqual(self.deal.events.count(), count)
        self.client.force_login(self.maya.user)
        another = Handoff.objects.create(workspace=self.ws, owner=self.maya, opportunity="Separate deal")
        wrong = reverse("evidence_detail", args=[self.ws.pk, another.pk, source.pk, rev.pk])
        self.assertEqual(self.client.get(wrong).status_code, 404)
        second_source = self.deal.sources.exclude(pk=source.pk).first()
        self.assertEqual(self.client.get(self.url("evidence_detail", second_source.pk, rev.pk)).status_code, 404)

    def test_source_categories_and_poc_inputs_checked_on_server(self):
        url = self.url("evidence_create")
        response = self.client.post(url, self.capture(category="poc"))
        self.assertContains(response, "Required for POC evidence.", count=4)
        self.assertEqual(self.client.post(url, self.capture(locator="")).context["form"].errors.keys(), {"locator"})
        for category in Source.Category.values:
            self.deal.refresh_from_db()
            data = self.capture(category=category, criterion="Count invoices", expected="500", observed="450", result="partial")
            response = self.client.post(url, data, follow=True)
            self.assertContains(response, "Figure 2")
            revision = response.context["revision"]
            self.assertEqual(revision.source.category, category)
            self.assertEqual(revision.author, self.maya.user)
            self.assertEqual(revision.result, "partial" if category == "poc" else "")
            self.assertEqual(revision.published_excerpt, "The export buffers invoices.")
            self.assertNotEqual(revision.private_excerpt, revision.published_excerpt)
        self.assertFalse(self.deal.events.filter(reason__contains="Private buffer").exists())

    def test_stale_draft_and_capture_cannot_overwrite_other_users_edits(self):
        before = self.deal.revision
        capture = self.client.post(self.url("evidence_create"), self.capture())
        self.assertEqual(capture.status_code, 302)
        values = {"opportunity": "Overwritten", "expected_revision": before}
        response = self.client.post(self.url("handoff_edit"), values)
        self.assertContains(response, f"current draft revision is {before + 1}", status_code=409)
        source = self.deal.sources.last()
        count = self.deal.events.count()
        response = self.client.post(self.url("evidence_revise", source.pk), self.capture())
        self.assertContains(response, "Reopen current revision", status_code=409)
        self.assertEqual(source.revisions.count(), 1)
        self.assertEqual(self.deal.events.count(), count)
        self.deal.refresh_from_db()
        self.assertEqual(self.deal.revision, before + 1)
        self.assertNotEqual(self.deal.opportunity, "Overwritten")

    def test_team_validation_and_contributor_authority(self):
        new_account = Account.objects.create(workspace=self.ws, name="Other buyer")
        member = Membership.objects.create(workspace=self.ws, user=get_user_model().objects.create_user("sales"), role="ae")
        viewer = Membership.objects.create(workspace=self.ws, user=get_user_model().objects.create_user("viewer"),
                                           role="viewer", account=self.deal.account)
        data = {"expected_revision": self.deal.revision, "opportunity": self.deal.opportunity, "owner": self.maya.pk,
                "lead": self.daniel.pk, "account": new_account.pk, "customer_reviewer": self.priya.pk,
                "contributors": [self.robin.pk], "viewers": [viewer.pk]}
        response = self.client.post(self.url("handoff_edit"), data)
        self.assertEqual(set(response.context["form"].errors), {"customer_reviewer", "viewers", "contributors"})
        data.update(account=self.deal.account_id, contributors=[member.pk])
        self.assertEqual(self.client.post(self.url("handoff_edit"), data).status_code, 302)
        self.client.force_login(viewer.user)
        self.assertEqual(self.client.get(self.url("handoff_detail")).status_code, 404)
        self.client.force_login(member.user)
        self.deal.refresh_from_db()
        edited = self.client.post(self.url("handoff_edit"), {"expected_revision": self.deal.revision, "opportunity": "Revised",
                                                             "owner": member.pk, "viewers": []})
        self.assertEqual(edited.status_code, 302)
        self.deal.refresh_from_db()
        self.assertEqual(self.deal.owner, self.maya)
        self.assertEqual(self.deal.opportunity, "Revised")
        self.assertTrue(self.deal.viewers.filter(pk=viewer.pk).exists())
        captured = self.client.post(self.url("evidence_create"), self.capture(), follow=True)
        self.assertEqual(captured.context["revision"].published_excerpt, "")
        self.deal.contributors.remove(member)
        self.assertEqual(self.client.get(self.url("handoff_detail")).status_code, 404)

    def test_seed_keeps_original_captures_and_respects_subsequent_changes(self):
        source = self.deal.sources.get(category="sow")
        first, second = source.revisions.order_by("number")
        self.assertEqual(first.locator, "Page 3, clause 4.1")
        self.assertNotEqual(first.pk, second.pk)
        self.assertNotEqual(first.private_excerpt, second.private_excerpt)
        self.assertEqual(self.deal.sources.get(category="discovery").revisions.get().published_excerpt, "")
        initial_events = self.deal.events.count()
        Handoff.objects.filter(pk=self.deal.pk).update(opportunity="Locally edited")
        seed()
        self.assertEqual(SourceRevision.objects.count(), 4)
        self.deal.refresh_from_db()
        self.assertEqual(self.deal.opportunity, "Locally edited")
        self.assertEqual(self.deal.events.count(), initial_events)
        self.assertEqual(self.deal.events.filter(action__in=["draft.created", "source.captured", "source.revised"]).count(), 5)
