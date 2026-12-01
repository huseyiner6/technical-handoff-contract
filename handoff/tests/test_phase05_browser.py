from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from playwright.sync_api import expect, sync_playwright

from handoff.models import Handoff
from .cedar_workflow import accept_cedar_baseline, open_workspace, propose_cedar_amendment
from .test_phase01_foundation import seed
from . import test_phase02_browser


class AmendmentBrowserTests(StaticLiveServerTestCase):
    def test_cedar_500_to_2000_review_compare_accept_and_retrieve_each_version(self):
        seed()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            maya, daniel, priya = [open_workspace(browser, name, self.live_server_url) for name in ("maya", "daniel", "priya")]
            workspace = maya.url
            handoff = accept_cedar_baseline(maya, daniel, priya)
            original = priya.url
            propose_cedar_amendment(maya)
            maya.goto(workspace)
            expect(maya.get_by_role("link", name="Current baseline · v1")).to_be_visible()
            expect(maya.get_by_text("Awaiting Daniel · Internal review")).to_be_visible()
            daniel.goto(workspace)
            daniel.get_by_role("link", name="v2 · Internal review").click()
            comparison = daniel.locator("#changes")
            expect(comparison.get_by_role("heading", name="Modified · R-17 · Requirement")).to_be_visible()
            expect(comparison.get_by_role("heading", name="Modified · AC-17 · Acceptance criterion")).to_be_visible()
            daniel.get_by_role("button", name="Approve v2 for customer review").click()
            maya.reload()
            expect(maya.get_by_role("link", name="Current baseline · v1")).to_be_visible()
            priya.goto(workspace)
            priya.get_by_role("link", name="Cedar invoice integration · v2").click()
            guest_diff = priya.locator("#changes")
            expect(guest_diff.get_by_text("Stage 500 representative invoices by 01:00 UTC.", exact=True)).to_be_visible()
            expect(guest_diff.get_by_text("Stage 2,000 representative invoices by 01:00 UTC.", exact=True)).to_be_visible()
            expect(priya.get_by_text("Requested by Maya", exact=False)).to_be_visible()
            self.assertNotIn("Internal copy of the decision", priya.content())
            self.assertNotIn("calls.example.invalid", priya.content())
            test_phase02_browser.DealBrowserTests.capture(priya, "customer-amendment-comparison")
            priya.get_by_role("button", name="Acknowledge v2 in full").click()
            priya.reload()
            expect(priya.get_by_text("v2 · Accepted", exact=True)).to_be_visible()
            current = priya.url
            priya.goto(original)
            expect(priya.get_by_text("v1 · Superseded", exact=True)).to_be_visible()
            expect(priya.locator("#AC-17")).to_contain_text("All 500 unique IDs")
            self.assertNotIn("2,000", priya.locator("#shared-agreement").inner_text())
            priya.goto(current)
            expect(priya.locator("#AC-17")).to_contain_text("All 2,000 unique IDs")
            maya.goto(handoff)
            expect(maya.get_by_role("link", name="Current baseline · v2")).to_be_visible()
            maya.get_by_role("link", name="v1 · Superseded").click()
            for decision in ("Approved for delivery", "Acknowledged in full"):
                expect(maya.get_by_text(decision, exact=True)).to_be_visible()
            browser.close()
        deal = Handoff.objects.get(fixture_key="cedar-invoice")
        versions = list(deal.versions.order_by("number"))
        self.assertEqual((deal.current_version_id, versions[1].parent_id), (versions[1].pk, versions[0].pk))
        for v in versions:
            self.assertEqual(list(v.decisions.values_list("actor__username", flat=True)), ["demo.daniel", "demo.priya"])
            self.assertEqual(v.shared["requirements"][0]["id"], "R-17")
            self.assertEqual(v.shared["requirements"][0]["criteria"][0]["id"], "AC-17")
