from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from handoff.models import DeliveryExport, DeliveryReceipt, Kickoff, SourceRevision
from .review_workflow import ReviewWorkflow


class DeliveryTests(ReviewWorkflow, TestCase):
    def setUp(self):
        self.make_ready_deal()
        self.v = self.freeze()
        self.author = self.session(self.maya)
        self.lead = self.session(self.daniel)
        self.guest = self.session(self.priya)
        self.pm_client = self.session(self.pm)
        self.delivery = self.route("delivery_page", self.v.pk)
        self.history = self.route("version_history", self.v.pk)
        self.download = self.route("delivery_file", self.v.pk, "json")
        self.erase = self.route("remove_capture", self.source.pk, self.capture.pk)

    def accept(self):
        link = self.approve(self.v)
        self.assertEqual(self.guest.post(link, {"action": "acknowledge"}).status_code, 302)

    def test_exact_package_permissions_current_roles_and_idempotent_transfer(self):
        self.assertEqual(self.lead.get(self.delivery).status_code, 404)
        self.accept()
        self.assertEqual(self.guest.get(self.download).status_code, 404)
        for actor in (self.author, self.guest):
            self.assertEqual(actor.post(self.delivery, {"action": "generate"}).status_code, 403)
        self.assertEqual(self.pm_client.post(self.delivery, {"action": "generate"}).status_code, 302)
        self.assertEqual(self.lead.post(self.delivery, {"action": "generate"}).status_code, 302)
        self.assertEqual(DeliveryExport.objects.count(), 1)
        self.assertEqual(self.deal.events.filter(action="delivery.exported").count(), 1)
        for route in (self.delivery, self.download, self.history):
            self.assertEqual(self.session(self.robin).get(route).status_code, 404)
            guest = self.guest.get(route)
            self.assertEqual(guest.status_code, 200)
            for secret in ("Vendor margin", "private.example.invalid", "PRIVATE commercial notes", "PRIVATE proposal"):
                self.assertNotContains(guest, secret)
        for actor in (self.pm_client, self.guest, self.author):
            for action in ("verify", "kickoff"):
                self.assertEqual(actor.post(self.delivery, {"action": action}).status_code, 403)
        today = timezone.localdate()
        for when in (today - timedelta(days=10), today + timedelta(days=1)):
            self.assertContains(self.lead.post(self.delivery, {"action": "kickoff", "held_on": when}),
                                "date on which this accepted version was current", status_code=400)
        self.assertFalse(Kickoff.objects.exists())
        self.assertEqual(self.lead.post(self.delivery, {"action": "kickoff", "held_on": today}).status_code, 302)
        self.assertEqual(self.lead.post(self.delivery, {"action": "kickoff", "held_on": today}).status_code, 302)
        self.assertEqual(Kickoff.objects.count(), 1)
        self.assertEqual(self.guest.post(self.history, {"action": "version.accepted"}).status_code, 405)
        self.deal.contributors.remove(self.pm)
        self.assertEqual(self.pm_client.get(self.download).status_code, 404)
        self.author.post(self.route("manage_invitation", self.v.pk, self.priya.pk), {"action": "revoke"})
        for route in (self.delivery, self.download, self.history):
            self.assertEqual(self.guest.get(route).status_code, 410)

    def test_review_receipt_and_kickoff_use_the_selected_authorized_version(self):
        self.accept()
        self.lead.post(self.delivery, {"action": "generate"})
        before = self.guest.get(self.invited(self.v, self.priya))
        self.assertIsNone(before.context["verified_receipt"])
        self.assertIsNone(before.context["kickoff_date"])
        saved = self.guest.get(self.download).content
        self.lead.post(self.delivery, {"action": "verify", "agreement_file": SimpleUploadedFile("agreement.json", saved),
                                      "destination": "Private delivery repository"})
        self.lead.post(self.delivery, {"action": "kickoff", "held_on": timezone.localdate()})
        self.deal.refresh_from_db()
        start = self.author.post(self.route("start_amendment", self.v.pk), {
            "expected_revision": self.deal.revision, "affected_ids": ["R-17"], "rationale": "Review capacity",
            "impact": "Recheck overnight volumes",
        })
        self.assertEqual(start.status_code, 302)
        successor = self.freeze()
        guest_link = self.approve(successor)
        self.guest.post(guest_link, {"action": "acknowledge"})
        current = self.guest.get(guest_link)
        self.assertIsNone(current.context["verified_receipt"])
        self.assertIsNone(current.context["kickoff_date"])
        self.assertContains(current, "Open v1 agreement")
        original = self.invited(self.v, self.priya)
        for visitor, route in [(self.guest, original), (self.lead, self.route("version_detail", self.v.pk))]:
            past = visitor.get(route)
            self.assertContains(past, "Kickoff held")
            self.assertContains(past, f"Receipt DR-{DeliveryReceipt.objects.get().pk}")
            self.assertNotContains(past, "Private delivery repository")
        self.author.post(self.route("manage_invitation", self.v.pk, self.priya.pk), {"action": "revoke"})
        self.assertNotContains(self.guest.get(original), "Kickoff held", status_code=410)
        self.assertNotContains(self.guest.get(guest_link), "Open v1 agreement")

    def test_retention_policy_raw_then_published_deletion_reaches_copied_fields_and_old_file(self):
        self.req.rationale = "Approved limit: " + self.capture.published_excerpt
        self.req.save()
        # Create a candidate that actually includes the copied passage.
        self.author.post(self.route("version_detail", self.v.pk), {"action": "withdraw", "reason": "Revise evidence: Vendor margin is private"})
        event = self.deal.events.get(action="review.withdraw")
        self.assertEqual(event.reason, "Revise evidence: [Private evidence]")
        self.v = self.freeze()
        self.accept()
        delivery = self.route("delivery_page", self.v.pk)
        file_url = self.route("delivery_file", self.v.pk, "json")
        self.lead.post(delivery, {"action": "generate"})
        original = self.guest.get(file_url).content
        settings_url = reverse("retention", args=[self.deal.workspace_id])
        for actor, status in [(self.guest, 403), (self.lead, 403), (self.session(self.robin), 404)]:
            self.assertEqual(actor.get(settings_url).status_code, status)
        self.assertEqual(self.lead.post(self.erase, {"scope": "published"}).status_code, 403)
        self.assertEqual(self.author.post(settings_url, {"action": "save", "raw_retention_days": 30}).status_code, 302)
        SourceRevision.objects.filter(pk=self.capture.pk).update(captured_at=timezone.now() - timedelta(days=31))
        self.assertEqual(self.author.post(settings_url, {"action": "apply"}).status_code, 302)
        self.capture.refresh_from_db()
        self.assertIsNotNone(self.capture.raw_removed_at)
        self.assertFalse(self.capture.external_url)
        self.assertIn("Removed", self.capture.private_excerpt)
        self.assertEqual(self.capture.published_excerpt, "Up to 500 invoices")
        self.assertEqual(self.guest.get(file_url).content, original)
        self.assertNotContains(self.author.get(self.route("version_detail", self.v.pk)), "Vendor margin")
        self.assertEqual(self.author.post(self.erase, {"scope": "published"}).status_code, 302)
        self.assertEqual(self.guest.get(file_url).status_code, 404)
        self.assertEqual(self.lead.post(delivery, {"action": "generate"}).status_code, 302)
        self.assertNotIn(b"Up to 500 invoices", self.guest.get(file_url).content)
        self.assertNotContains(self.author.get(self.route("handoff_history")), "Vendor margin")
        for version in self.deal.versions.all():
            self.assertNotIn("Up to 500 invoices", str(version.shared) + str(version.internal))
            self.assertNotIn("Vendor margin", str(version.internal))
        self.req.refresh_from_db()
        self.assertIn("[Removed", self.req.rationale)
        self.assertEqual(self.lead.post(delivery, {"action": "verify", "agreement_file": SimpleUploadedFile("saved.json", original),
                         "destination": "Cedar delivery"}).status_code, 400)
        self.assertFalse(DeliveryReceipt.objects.exists())
        self.assertEqual(self.deal.events.filter(action="retention.shared_removed").count(), 1)
        self.assertEqual(self.author.post(self.erase, {"scope": "published"}).status_code, 302)
        self.assertEqual(self.deal.events.filter(action="retention.shared_removed").count(), 1)
