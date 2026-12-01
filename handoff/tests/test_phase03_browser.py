import re

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from playwright.sync_api import expect, sync_playwright

from .cedar_workflow import resolve_cedar_scope
from .test_phase01_foundation import EXAMPLE_PASSWORD, seed
from . import test_phase02_browser


class ScopeBrowserTests(StaticLiveServerTestCase):
    def test_maya_resolves_r17_sets_ac17_and_reopens_pinned_evidence_after_a_new_revision(self):
        seed()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={"width": 1240, "height": 900})
            page.set_default_timeout(6000)
            page.goto(self.live_server_url)
            page.get_by_label("Username").fill("demo.maya")
            page.get_by_label("Password").fill(EXAMPLE_PASSWORD)
            page.get_by_role("button", name="Sign in").click()
            page.get_by_role("link", name="Northline").click()
            page.get_by_role("link", name="Cedar invoice integration").click()
            deal_url = page.url
            page.get_by_role("link", name="Check readiness").click()
            summary = page.locator("#readiness")
            expect(summary.get_by_text(re.compile("Resolve the material conflict"))).to_be_visible()
            expect(summary.get_by_text(re.compile("Map this POC"))).to_be_visible()
            expect(summary.get_by_text(re.compile("go-live definition"))).to_be_visible()
            test_phase02_browser.DealBrowserTests.capture(page, "cedar-blockers")
            link = summary.get_by_role("link", name=re.compile("Resolve the material conflict"))
            link.focus()
            link.press("Enter")
            expect(page.get_by_label("Resolution", exact=True)).to_be_focused()
            page.goto(deal_url)
            resolve_cedar_scope(page)

            ready_url = page.url
            page.reload()
            expect(page.get_by_role("heading", name="Ready for review")).to_be_visible()
            expect(page.get_by_text("Near-real-time invoice sync is excluded from delivery.", exact=True)).to_be_visible()
            expect(page.get_by_text("Open · Priya")).to_be_visible()
            req = page.locator("article#R-17")
            expect(req.get_by_text("All 500 unique IDs appear exactly once by 02:00 UTC and totals match.")).to_be_visible()
            test_phase02_browser.DealBrowserTests.capture(page, "cedar-ready")

            for title, locator in (("Cedar discovery transcript", "18:42"), ("Invoice export POC worksheet", "Invoice export sheet, row 12"),
                                   ("Cedar statement of work", "Page 3, clause 4.1")):
                ref = req.locator("details").filter(has_text=title)
                ref.locator("summary").click()
                ref.get_by_role("link").click()
                expect(page.get_by_text(locator, exact=True)).to_be_visible()
                expect(page.get_by_role("link", name="R-17 · Invoice delivery frequency and volume")).to_be_visible()
                if title == "Cedar statement of work":
                    pinned_url = page.url
                    page.get_by_role("link", name="Add source revision").click()
                    page.get_by_label("Source version or date").fill("SOW revision 3")
                    page.get_by_label("Private captured excerpt or observation").fill("Later proposal for a different cadence.")
                    page.get_by_role("button", name="Save capture").click()
                    self.assertNotEqual(page.url, pinned_url)
                page.goto(ready_url)

            original = req.locator("details").filter(has_text="Cedar statement of work")
            original.locator("summary").click()
            original.get_by_role("link").click()
            self.assertEqual(page.url, pinned_url)
            expect(page.get_by_text("The invoice integration delivers a nightly export to Cedar Retail.", exact=True)).to_be_visible()
            test_phase02_browser.DealBrowserTests.capture(page, "pinned-sow")
            page.get_by_role("link", name="R-17 · Invoice delivery frequency and volume").click()
            page.get_by_role("link", name="Unresolved items").click()
            expect(page.get_by_text("No unresolved requirements.")).to_be_visible()
            page.set_viewport_size({"width": 390, "height": 844})
            page.goto(ready_url)
            self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
            page.get_by_role("link", name="Edit R-17").click()
            evidence = page.get_by_label("Supports this requirement")
            self.assertTrue(evidence.evaluate("select => select.scrollWidth <= select.clientWidth"))
            self.assertEqual(evidence.locator("option:checked").count(), 2)
            browser.close()
