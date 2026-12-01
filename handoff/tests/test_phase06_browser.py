"""Exercise the shipped server, files and recovery commands on private temporary databases."""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

from django.test import SimpleTestCase
from playwright.sync_api import expect, sync_playwright

from .cedar_workflow import accept_cedar_baseline, open_workspace, propose_cedar_amendment
from .test_phase01_foundation import EXAMPLE_PASSWORD


ROOT = Path(__file__).resolve().parents[2]


def command(data, *args):
    return subprocess.run([sys.executable, "manage.py", *args], cwd=ROOT, env={**os.environ, "HANDOFF_DATA_DIR": str(data)},
                          check=True, capture_output=True, text=True)


@contextmanager
def server(data, port, log):
    address = f"127.0.0.1:{port}"
    url = f"http://{address}"
    with log.open("ab") as output:
        process = subprocess.Popen([sys.executable, "manage.py", "runserver", address, "--noreload", "--insecure"],
                                   cwd=ROOT, env={**os.environ, "HANDOFF_DATA_DIR": str(data)}, stdout=output, stderr=output)
        try:
            for _ in range(100):
                if process.poll() is not None:
                    raise RuntimeError("Local verification server exited before startup.")
                try:
                    with urlopen(url + "/sign-in/", timeout=1):
                        break
                except (URLError, TimeoutError):
                    time.sleep(0.1)
            else:
                raise RuntimeError("Local verification server did not start.")
            yield url
        finally:
            process.terminate()
            process.wait(timeout=8)


def save_download(page, label, folder):
    with page.expect_download() as pending:
        page.get_by_role("link", name=label, exact=True).click()
    path = folder / pending.value.suggested_filename
    pending.value.save_as(path)
    return path


def confirm(page, file, destination="cedar-delivery/agreements"):
    page.get_by_label("Saved JSON agreement").set_input_files(file)
    page.get_by_label("Destination reference").fill(destination)
    page.get_by_role("button", name=re.compile("Confirm receipt for")).click()


def generate(page):
    page.get_by_role("button", name="Generate delivery package").click()


def extra_identity(browser, base):
    robin = browser.new_context().new_page()
    robin.goto(base)
    robin.get_by_label("Username").fill("demo.robin")
    robin.get_by_label("Password").fill(EXAMPLE_PASSWORD)
    robin.get_by_role("button", name="Sign in").click()
    return robin


class DeliveryRecoveryBrowserTests(SimpleTestCase):
    def test_saved_delivery_files_version_history_erasure_restart_and_restore(self):
        with tempfile.TemporaryDirectory(prefix="cedar-delivery-") as tmp, sync_playwright() as playwright:
            root = Path(tmp)
            data, restored = root / "live", root / "restored"
            folder = root / "delivery"
            folder.mkdir()
            command(data, "migrate", "--noinput")
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", int(os.environ.get("HANDOFF_EXAMPLE_PORT", "0"))))
                port = probe.getsockname()[1]
            browser = playwright.chromium.launch()
            log = root / "server.log"
            with server(data, port, log) as url:
                # Begin on the same empty installation that will host the seeded example.
                independent = browser.new_context().new_page()
                independent.goto(url)
                independent.get_by_role("link", name="Create an account").click()
                independent.get_by_label("Username").fill("river")
                independent.get_by_label("Password", exact=True).fill("Lakeside-Example-420")
                independent.get_by_label("Password confirmation").fill("Lakeside-Example-420")
                independent.get_by_role("button", name="Create account").click()
                independent.get_by_role("link", name="Create workspace").click()
                independent.get_by_label("Workspace name").fill("River Consulting")
                independent.get_by_role("button", name="Create workspace").click()
                expect(independent.get_by_text("No handoffs yet")).to_be_visible()
                independent.get_by_role("link", name="Create handoff").click()
                independent.get_by_label("Opportunity name").fill("River warehouse integration")
                independent.get_by_label("CRM context").fill("Separate pilot pending discovery")
                independent.get_by_role("button", name="Save draft").click()
                independent_url = independent.url
                independent.reload()
                expect(independent.get_by_text("Separate pilot pending discovery")).to_be_visible()
                independent.get_by_role("button", name="Submit for internal review").click()
                expect(independent.get_by_role("heading", name="Submission blocked")).to_be_visible()
                expect(independent.get_by_role("link", name=re.compile("Complete customer account"))).to_be_visible()
                command(data, "seed_example")
                maya, daniel, priya = [open_workspace(browser, name, url) for name in ("maya", "daniel", "priya")]
                workspace_url = maya.url
                handoff = accept_cedar_baseline(maya, daniel, priya)
                v1_guest = priya.url
                daniel.reload()
                version_url = daniel.url
                daniel.get_by_role("link", name="Delivery package").click()
                v1 = daniel.url
                expect(daniel.get_by_text("No current export for v1.")).to_be_visible()
                generate(daniel)
                archive = save_download(daniel, "Download package", folder)
                with zipfile.ZipFile(archive) as package:
                    self.assertEqual(set(package.namelist()), {archive.stem + ".md", archive.stem + ".json"})
                    package.extractall(folder)
                md, saved = archive.with_suffix(".md"), archive.with_suffix(".json")
                reader = browser.new_context().new_page()
                reader.goto(md.as_uri())
                expect(reader.locator("body")).to_contain_text("All 500 unique IDs")
                doc = json.loads(saved.read_bytes())
                self.assertEqual(archive.name, f"handoff-{doc['handoff_id']}-v1.zip")
                self.assertEqual(doc["schema_version"], 1)
                self.assertEqual(doc["version_url"], version_url)
                self.assertEqual([r["actor"] for r in doc["approvals"]], ["Daniel", "Priya"])
                self.assertEqual(doc["go_live_criteria"], ["AC-17"])
                self.assertEqual(doc["requirements"][0]["criteria"][0]["id"], "AC-17")
                for text in (reader.locator("body").inner_text(), saved.read_text()):
                    for expected in ("AC-17", "R-17", "02:00 UTC", "Near-real-time", "Before user acceptance testing",
                                     "Action" if text.startswith("#") else "action", "S-", "REV-", "NORTH-017"):
                        self.assertIn(expected, text)
                    for private in ("Internal copy of the decision", "calls.example.invalid", "Your invoices will sync"):
                        self.assertNotIn(private, text)
                for label, expected in (("Download Markdown", md), ("Download JSON", saved)):
                    (root / "individual").mkdir(exist_ok=True)
                    self.assertEqual(save_download(daniel, label, root / "individual").read_bytes(), expected.read_bytes())
                evidence = os.environ.get("HANDOFF_DELIVERY_EVIDENCE")
                if evidence:
                    for example in (md, saved):
                        shutil.copy2(example, Path(evidence) / example.name)
                    daniel.screenshot(path=str(Path(evidence) / "delivery-preview.png"), full_page=True)
                for invalid in (b"not JSON", saved.read_bytes() + b"\n"):
                    altered = folder / "altered.json"
                    altered.write_bytes(invalid)
                    confirm(daniel, altered)
                    expect(daniel.get_by_role("alert")).to_contain_text("unchanged JSON")
                    expect(daniel.get_by_text("Awaiting receipt verification.")).to_be_visible()
                confirm(daniel, saved)
                receipt = daniel.get_by_role("status").inner_text()
                self.assertRegex(receipt, r"Receipt DR-\d+ confirms v1")
                confirm(daniel, saved)
                expect(daniel.get_by_role("status")).to_have_text(receipt)
                daniel.get_by_role("button", name="Record kickoff for v1").click()
                expect(daniel.get_by_text(re.compile(r"Held .* · v1 · Daniel"))).to_be_visible()

                propose_cedar_amendment(maya)
                daniel.goto(workspace_url)
                daniel.get_by_role("link", name="v2 · Internal review").click()
                daniel.get_by_role("button", name="Approve v2 for customer review").click()
                priya.goto(workspace_url)
                priya.get_by_role("link", name="Cedar invoice integration · v2").click()
                priya.get_by_role("button", name="Acknowledge v2 in full").click()
                daniel.reload()
                daniel.get_by_role("link", name="Delivery package").click()
                v2 = daniel.url
                generate(daniel)
                second = save_download(daniel, "Download JSON", folder)
                second_md = save_download(daniel, "Download Markdown", folder)
                reader.goto(second_md.as_uri())
                expect(reader.locator("body")).to_contain_text("All 2,000 unique IDs")
                self.assertEqual(second.name, f"handoff-{doc['handoff_id']}-v2.json")
                self.assertEqual(second_md.name, second.with_suffix(".md").name)
                for text in (second.read_text(), second_md.read_text()):
                    for expected in ("R-17", "AC-17", "Daniel", "Priya", "2,000 unique IDs", "Before user acceptance testing"):
                        self.assertIn(expected, text)
                    for private in ("Internal copy of the decision", "calls.example.invalid", "Your invoices will sync"):
                        self.assertNotIn(private, text)
                if evidence:
                    for example in (second_md, second):
                        shutil.copy2(example, Path(evidence) / example.name)
                v2_doc = json.loads(second.read_bytes())
                self.assertEqual(v2_doc["parent_contract_id"], doc["contract_id"])
                self.assertEqual(v2_doc["requirements"][0]["id"], "R-17")
                self.assertIn("2,000 unique IDs", second.read_text())
                confirm(daniel, saved)
                expect(daniel.get_by_role("alert")).to_contain_text("unchanged JSON")
                daniel.goto(v1)
                confirm(daniel, second)
                expect(daniel.get_by_role("alert")).to_contain_text("unchanged JSON")
                confirm(daniel, saved)
                expect(daniel.get_by_role("status")).to_have_text(receipt)
                daniel.goto(v2)
                expect(daniel.get_by_text("Awaiting receipt verification.")).to_be_visible()
                confirm(daniel, second)
                daniel.get_by_role("link", name="Handoff history").click()
                history_url = daniel.url
                entries = daniel.get_by_role("list", name="Events in chronological order")
                kickoff = entries.get_by_role("listitem").filter(has_text="Kickoff recorded")
                expect(kickoff).to_contain_text("Daniel")
                if evidence:
                    daniel.screenshot(path=str(Path(evidence) / "handoff-history.png"), full_page=True)
                    (Path(evidence) / "handoff-history.txt").write_text(entries.inner_text() + "\n")
                kickoff.get_by_role("link", name="Open v1 agreement").click()
                expect(daniel.get_by_text("v1 · Superseded", exact=True)).to_be_visible()

                priya.goto(v1_guest)
                priya.get_by_role("link", name="Delivery package").click()
                direct_file = priya.get_by_role("link", name="Download JSON").get_attribute("href")
                direct_history = priya.get_by_role("link", name="Handoff history").get_attribute("href")
                self.assertEqual(priya.request.get(url + direct_file).body(), saved.read_bytes())
                priya.get_by_role("link", name="Handoff history").click()
                self.assertNotIn("cedar-delivery/agreements", priya.content())
                self.assertNotIn("Internal copy of the decision", priya.content())
                maya.goto(version_url)
                maya.get_by_role("button", name="Revoke invitation").click()
                robin = extra_identity(browser, url)
                for route in (url + direct_file, url + direct_history, v1):
                    self.assertEqual(priya.request.get(route).status, 410)
                    self.assertEqual(robin.request.get(route).status, 404)

                maya.goto(handoff)
                maya.get_by_role("link", name="Joint cadence clarification").click()
                for scope in ("raw", "published"):
                    maya.get_by_text("Remove source material", exact=True).click()
                    maya.get_by_label("Removal scope").select_option(scope)
                    maya.get_by_role("button", name="Remove selected material").click()
                    expect(maya.get_by_text(re.compile("Raw capture removed [0-9]"))).to_be_visible()
                    self.assertNotIn("Internal copy of the decision", maya.content())
                    daniel.goto(v1)
                    if scope == "raw":
                        self.assertEqual(save_download(daniel, "Download JSON", root / "individual").read_bytes(), saved.read_bytes())
                        expect(daniel.get_by_text("Nightly export of up to 500 invoices. Near-real-time sync is excluded.", exact=True)).to_be_visible()
                published = "Nightly export of up to 500 invoices. Near-real-time sync is excluded."
                for route in (v1, v2):
                    daniel.goto(route)
                    expect(daniel.get_by_text(re.compile("Prior receipt DR-"))).to_be_visible()
                    generate(daniel)
                    clean = save_download(daniel, "Download JSON", root / "individual")
                    self.assertNotIn(published, clean.read_text())
                    self.assertIn("[Removed ", clean.read_text())
                confirm(daniel, second)
                expect(daniel.get_by_role("alert")).to_contain_text("unchanged JSON")
                priya.goto(history_url)
                self.assertNotIn(published, priya.content())
                self.assertNotIn("Kickoff recorded", priya.content())  # v1 invitation was revoked.
                maya.goto(handoff)
                maya.get_by_role("link", name="Start a change request").click()
                maya.get_by_label(re.compile("R-17 · Invoice delivery")).check()
                maya.get_by_label("Reason for the change").fill("Review next quarter’s delivery volumes.")
                maya.get_by_label("Expected impact on scope, timing or effort").fill("Estimate the test effort.")
                maya.get_by_role("button", name="Create amendment draft").click()
                expect(maya.get_by_role("link", name="Current baseline · v2")).to_be_visible()
                backup = root / "backup.sqlite3"
                command(data, "backup_handoff", str(backup))
            restored.mkdir()
            shutil.copyfile(backup, restored / "db.sqlite3")
            command(restored, "migrate", "--noinput")
            for recovered in (data, restored):
                with self.subTest(database=recovered.name), server(recovered, port, log) as url:
                    author = open_workspace(browser, "maya", url)
                    expect(author.get_by_role("link", name="Current baseline · v2")).to_be_visible()
                    author.goto(handoff)
                    expect(author.get_by_text("Review next quarter’s delivery volumes.", exact=True)).to_be_visible()
                    lead = open_workspace(browser, "daniel", url)
                    lead.goto(v1)
                    expect(lead.get_by_text(re.compile("Prior receipt DR-"))).to_be_visible()
                    expect(lead.get_by_text(re.compile(r"Held .* · v1 · Daniel"))).to_be_visible()
                    lead.goto(v2)
                    self.assertEqual(lead.get_by_role("link", name="Download JSON").count(), 1)
                    self.assertNotIn(published, lead.content())
                    customer = open_workspace(browser, "priya", url)
                    self.assertEqual(customer.request.get(v1).status, 410)
                    self.assertEqual(customer.request.get(v2).status, 200)
                    self.assertEqual(extra_identity(browser, url).request.get(v2).status, 404)
            # Reset the populated fixture on the live database after verifying the independent restore.
            command(data, "seed_example", "--reset")
            with server(data, port, log) as url:
                independent.goto(independent_url)
                expect(independent.get_by_text("Separate pilot pending discovery")).to_be_visible()
                author = open_workspace(browser, "maya", url)
                expect(author.get_by_role("link", name="Current baseline · v2")).to_have_count(0)
                author.get_by_role("link", name="Cedar invoice integration").click()
                author.get_by_role("button", name="Submit for internal review").click()
                expect(author.get_by_role("heading", name="Submission blocked")).to_be_visible()
                expect(extra_identity(browser, url).get_by_role("link", name="Juniper Systems")).to_be_visible()
            browser.close()
            for restricted in ("Your invoices will sync", "Internal copy of the decision", published):
                self.assertNotIn(restricted, log.read_text())
