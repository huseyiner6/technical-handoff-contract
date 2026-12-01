"""Run the Cedar agreement from a blocked draft to its accepted successor by keyboard."""
import os
import re
import tempfile
from pathlib import Path

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from playwright.sync_api import expect, sync_playwright

from .test_phase01_foundation import EXAMPLE_PASSWORD, seed


class KeyboardSession:
    def __init__(self, browser, url, identity):
        self.page = browser.new_context(locale="en-US").new_page()
        self.page.goto(url)
        self.keys = self.page.keyboard
        self.text("Username", "demo." + identity)
        self.text("Password", EXAMPLE_PASSWORD)
        self.button("Sign in")
        self.link(re.compile(r"^Northline "))

    def reach(self, control):
        expect(control).to_be_visible()
        for _ in range(120):
            if control.evaluate("e => e === document.activeElement"):
                visible = control.evaluate("""e => e.matches(':focus-visible') &&
                    parseFloat(getComputedStyle(e).outlineWidth) > 0 &&
                    getComputedStyle(e).outlineStyle !== 'none'""")
                if not visible:
                    raise AssertionError(f"No visible focus on {control}")
                return
            self.keys.press("Tab")
        raise AssertionError(f"Tab could not reach {control} on {self.page.title()}")

    def link(self, name):
        self.reach(self.page.get_by_role("link", name=name, exact=True))
        self.keys.press("Enter")

    def button(self, name):
        self.reach(self.page.get_by_role("button", name=name, exact=True))
        self.keys.press("Enter")

    def field(self, label):
        field = self.page.get_by_label(label, exact=True)
        self.reach(field)
        return field

    def text(self, label, value):
        field = self.field(label)
        self.keys.press("ControlOrMeta+a")
        self.keys.insert_text(value)
        expect(field).to_have_value(value)

    def choose(self, label, prefix):
        field = self.field(label)
        self.keys.type(prefix)
        expect(field.locator("option:checked")).to_have_text(re.compile("^" + re.escape(prefix)))

    def check(self, label):
        field = self.field(label)
        self.keys.press("Space")
        expect(field).to_be_checked()


class KeyboardWalkthroughTests(StaticLiveServerTestCase):
    def test_cedar_keyboard_from_failed_submission_to_two_accepted_versions(self):
        seed()
        with sync_playwright() as playwright, tempfile.TemporaryDirectory() as directory:
            browser = playwright.chromium.launch()
            maya, daniel, priya = [KeyboardSession(browser, self.live_server_url, identity)
                                    for identity in ("maya", "daniel", "priya")]
            maya.link("Cedar invoice integration")
            maya.button("Submit for internal review")
            expect(maya.page.get_by_role("heading", name="Submission blocked")).to_be_visible()
            maya.link(re.compile("Resolve the material conflict on R-17"))
            resolution = maya.page.get_by_label("Resolution", exact=True)
            expect(resolution).to_be_focused()
            maya.reach(resolution)
            evidence = os.environ.get("HANDOFF_SCREENSHOTS")
            if evidence:
                Path(evidence).mkdir(exist_ok=True, parents=True)
                maya.page.screenshot(path=str(Path(evidence) / "keyboard-blocker-focus.png"))
            maya.link("Cedar invoice integration")
            self.resolve_draft(maya)
            maya.link("Check readiness")
            expect(maya.page.get_by_role("heading", name="Ready for review")).to_be_visible()
            maya.button("Submit for internal review")
            self.accept(daniel, priya, 1)
            self.deliver(daniel, 1, Path(directory))

            maya.link("Northline")
            maya.link("Current baseline · v1")
            maya.link("Start a change request")
            maya.check(re.compile("R-17 · Invoice delivery"))
            maya.check("AC-17 · Nightly invoice reconciliation")
            maya.text("Reason for the change", "Cedar needs a 2,000-invoice nightly export.")
            maya.text("Expected impact on scope, timing or effort", "Verify 2,000 IDs within the same overnight window.")
            maya.button("Create amendment draft")
            maya.link("Scope matrix")
            maya.link("Edit R-17")
            maya.text("Customer-visible rationale", "The nightly export shall process up to 2,000 invoices.")
            maya.button("Save changes")
            maya.link("Edit AC-17")
            maya.text("Operating conditions", "Stage 2,000 representative invoices by 01:00 UTC.")
            maya.text("Observable pass condition", "All 2,000 unique IDs appear once by 02:00 UTC and totals match.")
            maya.button("Save changes")
            maya.link("Check readiness")
            maya.button("Submit for internal review")
            self.accept(daniel, priya, 2)
            self.deliver(daniel, 2, Path(directory))
            daniel.link("Handoff history")
            kickoff = daniel.page.get_by_role("listitem").filter(has_text="Kickoff recorded")
            daniel.reach(kickoff.get_by_role("link", name="Open v1 agreement"))
            daniel.keys.press("Enter")
            expect(daniel.page.get_by_text("v1 · Superseded", exact=True)).to_be_visible()
            browser.close()

    def resolve_draft(self, maya):
        maya.link("Capture evidence")
        maya.choose("Source type", "Clarification")
        maya.text("Artifact title", "Joint cadence clarification")
        maya.text("Source system or originator", "Northline commercial owner and Cedar technical owner")
        maya.text("Source version or date", "2026-04-14")
        maya.text("Locator", "Signed clarification, paragraph 2")
        maya.choose("Capture type", "Direct quotation")
        maya.text("Private captured excerpt or observation", "The parties confirmed the overnight limit.")
        maya.text("Customer-shareable excerpt", "Nightly delivery of 500 invoices. Near-real-time sync is excluded.")
        maya.button("Save capture")
        maya.link("Cedar invoice integration")
        maya.link("Scope matrix")
        maya.link("Edit R-17")
        maya.choose("Scope decision", "In scope")
        maya.text("Customer-visible rationale", "The signed clarification commits to 500 invoices nightly.")
        supporting = maya.field("Supports this requirement")
        # The signed SOW and new clarification are adjacent in this fixture's source list.
        maya.keys.press("End")
        maya.keys.press("Shift+ArrowUp")
        self.assertEqual(supporting.locator("option:checked").count(), 2)
        self.assertIn("Cedar statement of work", supporting.locator("option:checked").first.inner_text())
        self.assertIn("Joint cadence clarification", supporting.locator("option:checked").last.inner_text())
        maya.button("Save changes")
        maya.link("Resolve conflict")
        maya.text("Resolution", "The parties agreed the nightly limit and excluded near-real-time sync.")
        maya.text("Responsible parties", "Northline commercial owner and Priya")
        date = maya.field("Resolution date")
        maya.keys.type("04142026")
        expect(date).to_have_value("2026-04-14")
        maya.choose("Resolution evidence", "Joint cadence clarification")
        maya.button("Save changes")
        maya.link("Add criterion")
        maya.text("Criterion", "Nightly invoice reconciliation")
        maya.text("Operating conditions", "Stage 500 representative invoices by 01:00 UTC.")
        maya.text("Verification procedure", "Run the export and compare source and destination invoice IDs.")
        maya.text("Observable pass condition", "All 500 unique IDs appear once by 02:00 UTC and totals match.")
        maya.choose("Verification owner", "Daniel")
        maya.button("Save changes")
        maya.link("Edit POC disposition")
        maya.choose("Mapped acceptance criterion", "AC-17")
        maya.button("Save changes")
        maya.link("Add scope note or obligation")
        maya.choose("Kind", "Exclusion")
        maya.text("Customer-visible description", "Near-real-time invoice sync is excluded.")
        maya.button("Save changes")
        maya.link("Add scope note or obligation")
        maya.choose("Kind", "Dependency")
        maya.text("Customer-visible description", "Cedar supplies representative invoice data.")
        maya.choose("Status", "Open")
        maya.choose("Owner", "Priya")
        maya.text("Action", "Provide representative invoices to Daniel.")
        maya.text("Due date or triggering milestone", "Before user acceptance testing")
        maya.text("Consequence", "Verification waits for the data.")
        maya.button("Save changes")
        maya.link("Edit outcome and go-live")
        maya.text("Customer-visible go-live definition", "Go live after Cedar supplies the data and AC-17 passes.")
        maya.check("AC-17 · Nightly invoice reconciliation")
        maya.check(re.compile("Cedar supplies representative invoice data"))
        maya.button("Save changes")

    def accept(self, daniel, priya, number):
        for session, decision in [(daniel, f"Approve v{number} for customer review"),
                                  (priya, f"Acknowledge v{number} in full")]:
            if number > 1:
                session.link("Northline")
            session.link("Review queue")
            session.link(f"Cedar invoice integration · v{number}")
            if number > 1:
                changes = session.page.locator("#changes")
                expect(changes).to_contain_text("R-17")
                expect(changes).to_contain_text("AC-17")
                expect(changes).to_contain_text("2,000")
            session.link("Record your decision")
            session.button(decision)
        expect(priya.page.get_by_text(f"v{number} · Accepted", exact=True)).to_be_visible()

    def deliver(self, daniel, number, folder):
        daniel.link("Northline")
        daniel.link(f"Current baseline · v{number}")
        daniel.link("Delivery package")
        daniel.button("Generate delivery package")
        with daniel.page.expect_download() as pending:
            daniel.link("Download JSON")
        saved = folder / pending.value.suggested_filename
        pending.value.save_as(saved)
        file_input = daniel.field("Saved JSON agreement")
        expect(file_input).to_be_focused()
        # Playwright supplies the saved download at the native file-picker boundary.
        file_input.set_input_files(saved)
        self.assertEqual(file_input.evaluate("input => Array.from(input.files, file => file.name)"), [saved.name])
        daniel.text("Destination reference", "cedar-delivery")
        daniel.button(f"Confirm receipt for v{number}")
        expect(daniel.page.get_by_role("status")).to_contain_text(f"confirms v{number}")
        if number == 1:
            daniel.button("Record kickoff for v1")
            expect(daniel.page.get_by_text(re.compile("Held .* · v1 · Daniel"))).to_be_visible()
