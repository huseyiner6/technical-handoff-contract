import os
from pathlib import Path

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from playwright.sync_api import expect, sync_playwright

from .test_phase01_foundation import EXAMPLE_PASSWORD, seed


class FoundationBrowserTests(StaticLiveServerTestCase):
    def test_keyboard_signup_and_empty_workspace(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            op = browser.new_context(viewport={"width": 1280, "height": 820})
            page = op.new_page()
            page.set_default_timeout(6000)
            page.goto(self.live_server_url)
            expect(page.get_by_role("heading", name="Sign in")).to_be_visible()
            self.capture(page, "sign-in")
            page.keyboard.press("Tab")
            expect(page.get_by_role("link", name="Skip to content")).to_be_focused()
            self.assertGreater(float(page.locator(":focus").evaluate("e => parseFloat(getComputedStyle(e).outlineWidth)")), 0)
            page.get_by_role("link", name="Create an account").click()
            page.get_by_label("Username").fill("river")
            page.get_by_label("Password", exact=True).fill("Local-Harbor-525")
            page.get_by_label("Password confirmation").fill("Local-Harbor-525")
            page.get_by_role("button", name="Create account").press("Enter")
            expect(page.get_by_text("No workspaces yet")).to_be_visible()
            page.get_by_role("link", name="Create workspace").click()
            page.get_by_label("Workspace name").fill("River Works")
            page.get_by_role("button", name="Create workspace").press("Enter")
            expect(page.get_by_text("No handoffs yet")).to_be_visible()
            self.capture(page, "empty-workspace")
            browser.close()

    def test_three_independent_login_sessions(self):
        seed()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            sessions = []
            for name, role in [("maya", "Solutions engineer"), ("daniel", "Implementation lead"), ("priya", "Customer technical owner")]:
                context = browser.new_context(viewport={"width": 390, "height": 844})
                guest = context.new_page()
                guest.goto(self.live_server_url)
                guest.get_by_label("Username").fill(f"demo.{name}")
                guest.get_by_label("Password").fill(EXAMPLE_PASSWORD)
                guest.get_by_role("button", name="Sign in").click()
                expect(guest.get_by_role("link", name="River Works")).to_have_count(0)
                guest.get_by_role("link", name="Northline").click()
                expect(guest.get_by_text(role, exact=False)).to_be_visible()
                expect(guest.get_by_role("link", name="People & accounts")).to_have_count(int(name == "maya"))
                self.assertTrue(guest.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                if name == "maya":
                    guest.get_by_role("link", name="People & accounts").click()
                    self.capture(guest, "members-mobile")
                sessions.append((guest, name))
            for tab, name in sessions:
                expect(tab.locator(".session-name")).to_have_text(name.title())
            browser.close()

    @staticmethod
    def capture(page, name):
        folder = os.environ.get("HANDOFF_SCREENSHOTS")
        if folder:
            Path(folder).mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(Path(folder) / f"{name}.png"), full_page=True)
