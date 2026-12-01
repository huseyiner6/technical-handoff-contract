import re

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from playwright.sync_api import expect, sync_playwright

from handoff.models import Handoff
from . import test_phase02_browser
from .cedar_workflow import open_workspace, resolve_cedar_scope
from .test_phase01_foundation import seed


class ReviewBrowserTests(StaticLiveServerTestCase):
    def test_three_sessions_resolve_submit_return_correct_and_acknowledge_a_frozen_candidate(self):
        seed()
        capture = test_phase02_browser.DealBrowserTests.capture
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            maya = open_workspace(browser, "maya", self.live_server_url)
            daniel = open_workspace(browser, "daniel", self.live_server_url)
            priya = open_workspace(browser, "priya", self.live_server_url)
            workspace = maya.url
            maya.get_by_role("link", name="Cedar invoice integration").click()
            handoff_url = maya.url
            submit = maya.get_by_role("button", name="Submit for internal review")
            submit.focus()
            submit.press("Enter")
            expect(maya.get_by_role("heading", name="Submission blocked")).to_be_visible()
            fix = maya.get_by_role("link", name=re.compile("Resolve the material conflict"))
            fix.focus()
            fix.press("Enter")
            expect(maya.get_by_label("Resolution", exact=True)).to_be_focused()
            maya.goto(handoff_url)
            resolve_cedar_scope(maya)
            maya.get_by_role("link", name="Preview customer view").click()
            draft_preview = maya.locator("#shared-agreement").inner_text()
            maya.get_by_role("link", name="Return to draft").click()
            submit.click()
            expect(maya.get_by_text("v1 · Internal review", exact=True)).to_be_visible()

            daniel.get_by_role("link", name="Review queue").click()
            daniel.get_by_role("link", name="Cedar invoice integration · v1").click()
            daniel.locator("summary").filter(has_text="Cedar discovery transcript").click()
            expect(daniel.get_by_text("Your invoices will sync in near-real time as they are created.")).to_be_visible()
            capture(daniel, "internal-review")
            priya.get_by_role("link", name="Review queue").click()
            expect(priya.get_by_text("No reviews assigned to you.")).to_be_visible()
            daniel.get_by_role("button", name="Approve v1 for customer review").click()
            priya.reload()
            priya.get_by_role("link", name="Cedar invoice integration · v1").click()
            retired_url = priya.url
            self.assertEqual(priya.locator("#shared-agreement").inner_text(), draft_preview)
            expect(priya.get_by_text("Before user acceptance testing", exact=True)).to_be_visible()
            expect(priya.get_by_text("Near-real-time invoice sync is excluded from delivery.", exact=True)).to_be_visible()
            self.assertNotIn("calls.example.invalid", priya.content())
            self.assertNotIn("Your invoices will sync in near-real time as they are created.", priya.content())
            self.assertNotIn("Internal copy of the decision", priya.content())
            capture(priya, "customer-review")
            priya.get_by_text("Request an item change", exact=True).click()
            priya.get_by_label("Affected item").select_option("AC-17")
            priya.get_by_label("Reason for the change").fill("Specify matching invoice currency totals.")
            priya.get_by_role("button", name="Request changes to v1").click()
            expect(priya.get_by_role("status")).to_contain_text("Changes requested on v1 for AC-17")
            priya.goto(retired_url)
            expect(priya.get_by_role("heading", name="Review invitation unavailable")).to_be_visible()

            maya.goto(handoff_url)
            maya.get_by_role("link", name="v1 · Changes requested").click()
            expect(maya.get_by_text("AC-17 · Specify matching invoice currency totals.")).to_be_visible()
            maya.goto(handoff_url)
            maya.get_by_role("link", name="Scope matrix").click()
            maya.get_by_role("link", name="Edit AC-17").click()
            new_rule = "All 500 unique IDs appear exactly once by 02:00 UTC and totals match per currency."
            maya.get_by_label("Observable pass condition").fill(new_rule)
            maya.get_by_role("button", name="Save changes").click()
            maya.goto(handoff_url)
            submit.click()
            expect(maya.get_by_text("v2 · Internal review", exact=True)).to_be_visible()
            priya.goto(workspace)
            expect(priya.get_by_role("link", name="Cedar invoice integration · v2")).to_have_count(0)
            daniel.goto(workspace)
            daniel.get_by_role("link", name="Review queue").click()
            daniel.get_by_role("link", name="Cedar invoice integration · v2").click()
            expect(daniel.get_by_text(new_rule, exact=True)).to_be_visible()
            daniel.get_by_role("button", name="Approve v2 for customer review").click()
            priya.goto(retired_url)
            expect(priya.get_by_role("heading", name="Review invitation unavailable")).to_be_visible()
            priya.goto(workspace)
            priya.get_by_role("link", name="Cedar invoice integration · v2").click()
            expect(priya.get_by_text(new_rule, exact=True)).to_be_visible()
            priya.set_viewport_size({"width": 390, "height": 844})
            self.assertTrue(priya.evaluate("document.documentElement.scrollWidth <= innerWidth"))
            priya.get_by_role("button", name="Acknowledge v2 in full").click()
            priya.reload()
            expect(priya.get_by_text("v2 · Accepted", exact=True)).to_be_visible()
            expect(priya.get_by_text("Acknowledged in full", exact=True)).to_be_visible()
            # The next Tab after the final document link continues down the phone layout.
            last_scope_link = priya.locator("#shared-agreement a").last
            last_scope_link.focus()
            last_scope_link.press("Tab")
            history = priya.get_by_role("link", name="Handoff history")
            expect(history).to_be_focused()
            self.assertGreater(history.bounding_box()["y"], last_scope_link.bounding_box()["y"])
            maya.goto(workspace)
            maya.get_by_role("link", name="Current baseline · v2").click()
            expect(maya.get_by_text("Approved for delivery", exact=True)).to_be_visible()
            expect(maya.get_by_text("Acknowledged in full", exact=True)).to_be_visible()
            capture(maya, "accepted-version")
            browser.close()
        deal = Handoff.objects.get(fixture_key="cedar-invoice")
        self.assertEqual(deal.current_version.number, 2)
        self.assertEqual(set(deal.current_version.decisions.values_list("actor__username", flat=True)),
                         {"demo.daniel", "demo.priya"})

