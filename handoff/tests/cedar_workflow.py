"""Complete the fictional Cedar draft through Maya's visible controls, starting on the deal page."""
import re

from playwright.sync_api import expect

from .test_phase01_foundation import EXAMPLE_PASSWORD


def open_workspace(browser, identity, base_url, **context_options):
    options = {"viewport": {"width": 1200, "height": 900}, **context_options}
    page = browser.new_context(**options).new_page()
    page.set_default_timeout(6500)
    page.goto(base_url)
    page.get_by_label("Username").fill(f"demo.{identity}")
    page.get_by_label("Password").fill(EXAMPLE_PASSWORD)
    page.get_by_role("button", name="Sign in").click()
    page.get_by_role("link", name="Northline").click()
    return page


def resolve_cedar_scope(page):
    page.get_by_role("link", name="Capture evidence").click()
    page.get_by_label("Source type").select_option("clarification")
    page.get_by_label("Artifact title").fill("Joint cadence clarification")
    page.get_by_label("Source system or originator").fill("Northline commercial owner and Priya, Cedar technical owner")
    page.get_by_label("Source version or date").fill("2026-04-14")
    page.get_by_label("Locator").fill("Signed clarification, paragraph 2")
    page.get_by_label("Capture type").select_option("quote")
    page.get_by_label("Private captured excerpt or observation").fill("Internal copy of the decision. The authorized parties agreed to nightly delivery only.")
    page.get_by_label("Customer-shareable excerpt").fill("Nightly export of up to 500 invoices. Near-real-time sync is excluded.")
    page.get_by_role("button", name="Save capture").click()
    page.get_by_role("link", name="Cedar invoice integration").click()
    page.get_by_role("link", name="Scope matrix").click()

    req = page.locator("article#R-17")
    req.get_by_role("link", name="Edit R-17").click()
    page.get_by_label("Scope decision").select_option("in")
    page.get_by_label("Customer-visible rationale").fill("The clarified SOW commits Northline to a nightly export of up to 500 invoices.")
    supported = page.get_by_label("Supports this requirement")
    # Preserve the signed SOW revision already selected and add the new clarification.
    values = supported.locator("option:checked").evaluate_all("(options) => options.map(option => option.value)")
    added = supported.get_by_role("option", name=re.compile("Joint cadence clarification")).get_attribute("value")
    supported.select_option([*values, added])
    page.get_by_role("button", name="Save changes").click()
    req.get_by_role("link", name="Resolve conflict", exact=True).click()
    page.get_by_label("Resolution", exact=True).fill("The parties confirmed nightly export of up to 500 invoices and excluded near-real-time sync.")
    page.get_by_label("Responsible parties").fill("Northline commercial owner and Priya of Cedar Retail")
    page.get_by_label("Resolution date").fill("2026-04-14")
    basis = page.get_by_label("Resolution evidence")
    basis.select_option(basis.get_by_role("option", name=re.compile("Joint cadence clarification")).get_attribute("value"))
    page.get_by_role("button", name="Save changes").click()

    req.get_by_role("link", name="Add criterion").click()
    page.get_by_label("Criterion", exact=True).fill("Nightly invoice reconciliation")
    page.get_by_label("Operating conditions").fill("Stage 500 representative invoices by 01:00 UTC.")
    page.get_by_label("Verification procedure").fill("Run the nightly export and compare source and destination invoice IDs.")
    page.get_by_label("Observable pass condition").fill("All 500 unique IDs appear exactly once by 02:00 UTC and totals match.")
    page.get_by_label("Verification owner").select_option(label="Daniel (demo.daniel)")
    page.get_by_role("button", name="Save changes").click()
    expect(req.get_by_role("heading", name="AC-17 · Nightly invoice reconciliation")).to_be_visible()

    page.get_by_role("link", name="Edit POC disposition").click()
    page.get_by_label("Mapped acceptance criterion").select_option(label="AC-17 · Nightly invoice reconciliation")
    page.get_by_role("button", name="Save changes").click()
    req.get_by_role("link", name="Add scope note or obligation").click()
    page.get_by_label("Kind").select_option("exclusion")
    page.get_by_label("Customer-visible description").fill("Near-real-time invoice sync is excluded from delivery.")
    page.get_by_role("button", name="Save changes").click()

    req.get_by_role("link", name="Add scope note or obligation").click()
    page.get_by_label("Kind").select_option("dependency")
    page.get_by_label("Customer-visible description").fill("Cedar provides representative invoice data.")
    page.get_by_label("Status").select_option("open")
    page.get_by_label("Owner", exact=True).select_option(label="Priya (demo.priya) · Cedar Retail")
    page.get_by_label("Action", exact=True).fill("Provide representative invoices to Daniel.")
    page.get_by_label("Due date or triggering milestone").fill("Before user acceptance testing")
    page.get_by_label("Consequence").fill("Verification cannot start until the data arrive.")
    page.get_by_role("button", name="Save changes").click()

    page.get_by_role("link", name="Edit outcome and go-live").click()
    page.get_by_label("Customer-visible go-live definition").fill("Go live after Cedar supplies the representative data and AC-17 passes.")
    page.get_by_label("AC-17 · Nightly invoice reconciliation").check()
    page.get_by_label(re.compile("Cedar provides representative invoice data")).check()
    page.get_by_role("button", name="Save changes").click()
    page.get_by_role("link", name="Check readiness").click()
    expect(page.get_by_role("heading", name="Ready for review")).to_be_visible()


def accept_cedar_baseline(maya, daniel, priya):
    """From three workspace pages, reach accepted v1 using only the product UI."""
    maya.get_by_role("link", name="Cedar invoice integration").click()
    handoff_url = maya.url
    resolve_cedar_scope(maya)
    maya.get_by_role("button", name="Submit for internal review").click()
    daniel.get_by_role("link", name="Review queue").click()
    daniel.get_by_role("link", name="Cedar invoice integration · v1").click()
    daniel.get_by_role("button", name="Approve v1 for customer review").click()
    priya.reload()
    priya.get_by_role("link", name="Cedar invoice integration · v1").click()
    priya.get_by_role("button", name="Acknowledge v1 in full").click()
    expect(priya.get_by_text("v1 · Accepted", exact=True)).to_be_visible()
    maya.goto(handoff_url)
    return handoff_url


def propose_cedar_amendment(maya):
    """From the accepted deal page, propose and freeze Cedar's 2,000-invoice v2."""
    maya.get_by_role("link", name="Start a change request").click()
    maya.get_by_label(re.compile("R-17 · Invoice delivery")).check()
    maya.get_by_label("AC-17 · Nightly invoice reconciliation").check()
    maya.get_by_label("Reason for the change").fill("Cedar needs to reconcile its growing nightly invoice volume.")
    maya.get_by_label("Expected impact on scope, timing or effort").fill("Raise nightly capacity to 2,000 invoices with the same 02:00 UTC deadline.")
    maya.get_by_role("button", name="Create amendment draft").click()
    expect(maya.get_by_role("link", name="Current baseline · v1")).to_be_visible()
    maya.get_by_role("link", name="Scope matrix").click()
    maya.get_by_role("link", name="Edit R-17").click()
    maya.get_by_label("Customer-visible rationale").fill("The amended nightly delivery limit is 2,000 invoices. Near-real-time sync remains excluded.")
    maya.get_by_role("button", name="Save changes").click()
    maya.get_by_role("link", name="Edit AC-17").click()
    maya.get_by_label("Operating conditions").fill("Stage 2,000 representative invoices by 01:00 UTC.")
    maya.get_by_label("Observable pass condition").fill("All 2,000 unique IDs appear exactly once by 02:00 UTC and totals match.")
    maya.get_by_role("button", name="Save changes").click()
    maya.get_by_role("link", name="Check readiness").click()
    maya.get_by_role("button", name="Submit for internal review").click()
