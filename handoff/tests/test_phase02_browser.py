import os
from pathlib import Path

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from playwright.sync_api import expect, sync_playwright

from .test_phase01_foundation import EXAMPLE_PASSWORD, seed


class DealBrowserTests(StaticLiveServerTestCase):
    @staticmethod
    def capture(page, name):
        folder = os.environ.get("HANDOFF_SCREENSHOTS")
        if folder:
            Path(folder).mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(Path(folder) / f"{name}.png"), full_page=True)

    def test_save_reopen_and_capture_transcript_poc_revised_sow_with_exact_locators(self):
        seed()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={"width": 1250, "height": 900})
            page.set_default_timeout(7000)
            page.goto(self.live_server_url)
            page.get_by_label("Username").fill("demo.maya")
            page.get_by_label("Password").fill(EXAMPLE_PASSWORD)
            page.get_by_role("button", name="Sign in").click()
            page.get_by_role("link", name="Northline").click()
            page.get_by_role("link", name="Create handoff").click()
            page.get_by_label("Opportunity name").fill("New Cedar evaluation")
            page.get_by_label("CRM context").fill("Delivery discovery pending")
            page.get_by_role("button", name="Save draft").click()
            expect(page.get_by_role("heading", name="Missing deal details")).to_be_visible()
            draft_url = page.url
            page.get_by_role("link", name="Northline").click()
            page.get_by_label("Find by opportunity or account").fill("new cedar")
            page.get_by_role("button", name="Search").click()
            page.get_by_role("link", name="New Cedar evaluation").click()
            page.reload()
            expect(page.get_by_text("Delivery discovery pending")).to_be_visible()
            page.get_by_role("link", name="Edit deal details").click()
            page.get_by_label("Customer account", exact=True).select_option(label="Cedar Retail")
            page.get_by_label("Implementation lead").select_option(label="Daniel (demo.daniel)")
            page.get_by_label("Customer technical reviewer").select_option(label="Priya (demo.priya) · Cedar Retail")
            page.get_by_label("Customer contact").fill("Priya")
            page.get_by_role("button", name="Save draft").click()
            expect(page.get_by_role("heading", name="Missing deal details")).to_have_count(0)

            for category, title, locator, kind, excerpt in [
                ("discovery", "Discovery session", "18:42", "quote", "The call promised near-real-time sync."),
                ("poc", "Billing evaluation", "Worksheet row 12", "observation", "500 invoices arrived overnight."),
                ("sow", "Commercial agreement", "Page 2, clause 4.1", "quote", "Cadence to be confirmed."),
            ]:
                page.goto(draft_url)
                page.get_by_role("link", name="Capture evidence").click()
                page.get_by_label("Source type").select_option(category)
                page.get_by_label("Artifact title").fill(title)
                page.get_by_label("Source system or originator").fill("Cedar technical evaluation")
                page.get_by_label("Source version or date").fill("Revision A")
                page.get_by_label("Locator").fill(locator)
                page.get_by_label("Capture type").select_option(kind)
                page.get_by_label("Private captured excerpt or observation").fill(excerpt)
                if category == "discovery":
                    page.get_by_label("External source link").fill("https://calls.example.invalid/record-01")
                if category == "poc":
                    for label, value in [("POC criterion", "Invoice batch"), ("Expected result", "500 by 02:00 UTC"),
                                         ("Observed result", "500 by 01:50 UTC")]:
                        page.get_by_label(label, exact=True).fill(value)
                    page.get_by_label("POC result status").select_option("passed")
                page.get_by_role("button", name="Save capture").click()
                expect(page.get_by_text(locator, exact=True)).to_be_visible()
                expect(page.get_by_text(excerpt, exact=True)).to_be_visible()
                if category == "discovery":
                    capture_url = page.url
                    broken_link = "https://calls.example.invalid/record-01"
                    page.route(broken_link, lambda route: route.abort("namenotresolved"))
                    with page.expect_event("requestfailed", predicate=lambda request: request.url == broken_link):
                        page.get_by_role("link", name=broken_link).click()
                    page.goto(capture_url)
                    expect(page.get_by_text(excerpt, exact=True)).to_be_visible()
                    expect(page.get_by_text("18:42", exact=True)).to_be_visible()
                if category == "poc":
                    expect(page.get_by_text("500 by 01:50 UTC")).to_be_visible()
                    expect(page.get_by_text("Passed", exact=True)).to_be_visible()

            old_url = page.url
            page.get_by_role("link", name="Add source revision").click()
            page.get_by_label("Source version or date").fill("Revision B")
            page.get_by_label("Locator").fill("Page 3, clause 4.1")
            page.get_by_label("Private captured excerpt or observation").fill("Export runs nightly.")
            page.get_by_label("Customer-shareable excerpt").fill("Nightly invoice export.")
            page.get_by_role("button", name="Save capture").click()
            new_url = page.url
            self.assertNotEqual(new_url, old_url)
            self.capture(page, "revised-sow")
            page.get_by_role("link", name="Revision 1", exact=True).click()
            self.assertEqual(page.url, old_url)
            expect(page.get_by_text("Page 2, clause 4.1", exact=True)).to_be_visible()
            expect(page.get_by_text("Cadence to be confirmed.", exact=True)).to_be_visible()
            page.get_by_role("link", name="Revision 2", exact=True).click()
            self.assertEqual(page.url, new_url)
            expect(page.get_by_text("Nightly invoice export.", exact=True)).to_be_visible()
            page.goto(draft_url)
            self.capture(page, "deal-evidence")
            page.get_by_role("link", name="Northline").click()
            self.capture(page, "handoff-list")
            browser.close()

    def test_new_workspace_first_partial_draft_reopens_after_sign_out(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={"width": 390, "height": 844})
            page.goto(self.live_server_url)
            page.get_by_role("link", name="Create an account").click()
            page.get_by_label("Username").fill("casey")
            page.get_by_label("Password", exact=True).fill("Kite-Harbor-924")
            page.get_by_label("Password confirmation").fill("Kite-Harbor-924")
            page.get_by_role("button", name="Create account").click()
            page.get_by_role("link", name="Create workspace").click()
            page.get_by_label("Workspace name").fill("First Delivery")
            page.get_by_role("button", name="Create workspace").click()
            expect(page.get_by_text("No handoffs yet")).to_be_visible()
            page.get_by_role("link", name="Create handoff").click()
            page.get_by_label("CRM link or external ID").fill("OPP-902")
            page.get_by_label("CRM context").fill("Pilot Account")
            page.get_by_role("button", name="Save draft").press("Enter")
            expect(page.get_by_role("heading", name="Missing deal details")).to_be_visible()
            page.get_by_role("button", name="Sign out").click()
            page.get_by_label("Username").fill("casey")
            page.get_by_label("Password", exact=True).fill("Kite-Harbor-924")
            page.get_by_role("button", name="Sign in").click()
            page.get_by_role("link", name="First Delivery").click()
            page.get_by_label("Find by opportunity or account").fill("902")
            page.get_by_role("button", name="Search").click()
            expect(page.get_by_text("Complete deal details")).to_be_visible()
            page.get_by_role("link", name="OPP-902").click()
            expect(page.get_by_text("Pilot Account")).to_be_visible()
            expect(page.get_by_role("link", name="Customer account")).to_be_visible()
            self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
            self.capture(page, "partial-draft-mobile")
            browser.close()
