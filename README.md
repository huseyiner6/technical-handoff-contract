# Technical Handoff Contract

A solutions engineer turns a sales promise into an agreement the implementation lead and customer can both approve. Each commitment has a source, an owner and a test for acceptance.

![Cedar Retail’s accepted v1 shows the 500-invoice nightly limit, the 02:00 UTC pass condition and decision receipts for Daniel and Priya.](docs/media/handoff-overview.png)

In the fictional Cedar Retail handoff, sales promised near-real-time sync. The proof of concept demonstrated a nightly export. Daniel, the implementation lead, and Priya, Cedar’s technical owner, accepted a nightly export of up to 500 invoices in v1. Their agreement excludes near-real-time sync.

[Walk through the example](#walk-through-the-cedar-agreement) · [Open the exported agreement](examples/cedar-delivery/handoff-1-v1.md) · [Run locally](#run-locally) · [Tests](#tests)

## From sales evidence to approved scope

![The unresolved invoice delivery requirement links a discovery call promising near-real-time sync to a statement of work specifying a nightly export.](docs/media/scope-conflict.png)

Maya, the solutions engineer, traces the disagreement to the call at 18:42 and the statement of work at clause 4.1. The team records the clarification and writes a test that Daniel can run. All 500 invoice IDs must arrive exactly once by 02:00 UTC, with matching totals.

## What happens when scope changes

![Priya’s comparison labels the v1 nightly limit of 500 invoices and the proposed v2 limit of 2,000 for R-17.](docs/media/amendment-diff.png)

Cedar later asks for 2,000 invoices a night. Both reviewers can compare the proposed change with v1. The original agreement applies until they accept v2, and the kickoff record still opens the version used that day.

The app runs locally with Django and SQLite. The browser tests exercise separate user identities, version history, Markdown and JSON exports, and verification of the saved delivery file. [Inspect the JSON export](examples/cedar-delivery/handoff-1-v1.json) · [Delivery and kickoff](#delivery-and-kickoff)

## Run locally

Install Python 3.12 with venv support. The commands below run from the repository root on macOS or Linux. Installation needs internet access. The application runs locally without external credentials.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python manage.py migrate
.venv/bin/python manage.py runserver --insecure 127.0.0.1:8000
```

Open [the local application](http://127.0.0.1:8000). The local development server uses `--insecure` to serve the bundled styles and fonts with Django debug mode disabled. Bind it to loopback. Stop the server with Ctrl+C and use the same start command to reopen your database.

### Start empty

Choose **Create an account**, register a local username and password, then select **Create workspace**. The new workspace opens its handoff list. Choose **Create handoff**, enter an opportunity name and choose **Save draft**. Follow the workspace breadcrumb and search for the name to reopen the draft. Choose **Submit for internal review** to see which deal details, evidence and scope items are still needed. You can return to this independent deal after seeding or resetting the example. Return to **Workspaces** in the breadcrumb to switch between teams.

Other people can register their own local identities from the sign-in page. Open **People & accounts** as an administrator, use **Add account** to register a customer, then use **Add member** to assign a registered username. Customer roles require a customer account. Use **Edit** beside a member to change their assignment.

### Load or reset the fictional example

```sh
.venv/bin/python manage.py seed_example
```

Sign out and sign in with each identity, or use separate browser profiles. The optional fictional accounts share the local demonstration password **Nightly-Example-500**.

| Username | Workspace | Assignment |
| --- | --- | --- |
| `demo.maya` | Northline | Maya, solutions engineer and workspace administrator |
| `demo.daniel` | Northline | Daniel, implementation lead |
| `demo.priya` | Northline | Priya, Cedar Retail customer technical owner |
| `demo.robin` | Juniper Systems | Robin, administrator in a separate tenant |

Running the seed again fills missing example memberships and accounts. To discard the Northline example workspace and rebuild it, run the command below. Reset identifies the example by a private fixture marker and preserves other workspaces, including a custom workspace named Northline.

```sh
.venv/bin/python manage.py seed_example --reset
```

SQLite data and an automatically generated local signing key live in the ignored `.local/` directory. Set `HANDOFF_DATA_DIR` before running commands to choose another private directory. Use the same directory for migration, setup and startup.

## Tests

Install the test browser once. On Linux hosts that need Chromium system libraries, use `install --with-deps chromium` in the first command.

```sh
.venv/bin/python -m playwright install chromium
./scripts/check
./scripts/check-phase 07
```

Both commands run the complete release suite, including Chromium and the migration check. To run one development phase, use `./scripts/check-phase NN` with 01 through 06. Tests use temporary databases. A failed check, missing browser, skip or empty suite returns a nonzero exit code.

The suite creates a deal from an empty installation, seeds Cedar alongside it, completes v1 and v2, opens both exported formats, verifies receipts, restarts the application, and checks a backup in a separate database. It exercises keyboard navigation from a failed submission through kickoff and the successor agreement. For each version, the test tabs to the labeled file input and checks visible focus. Playwright selects the downloaded JSON there, and the test submits the receipt form by keyboard.

### Reproduce the README screenshots

After installing the requirements and Chromium above, run this command from the repository root. Choose a different output directory to inspect a fresh set beside the published images.

```sh
.venv/bin/python scripts/capture-readme --output-dir docs/media
```

The command starts a temporary SQLite database with the fictional Cedar example and signs Maya, Daniel and Priya into separate Chromium sessions. It captures Maya's unresolved scope review, Daniel's accepted v1 and Priya's pending v2 comparison after the v1 kickoff. Receipt timestamps reflect the capture time.

## Walk through the Cedar agreement

Load the fictional example, then use separate browser profiles for Maya, Daniel and Priya. Follow these steps in order to keep the original delivery and kickoff bound to v1.

1. As Maya, open **Northline → Cedar invoice integration** and choose **Submit for internal review**. Follow the material conflict link to its resolution field, then return to the deal. [Resolve the Cedar scope](#resolve-the-cedar-scope).
2. Compare Maya’s customer preview with what Priya sees after Daniel approves. Priya acknowledges v1. [Review the agreement](#review-the-agreement).
3. As Daniel, save the v1 files, open the Markdown, confirm the JSON receipt and record kickoff. [Delivery and kickoff](#delivery-and-kickoff).
4. As Maya, propose the 2,000-invoice amendment. As Daniel and Priya, compare the versions and approve v2. Download v2 and follow the kickoff event back to v1. [Amend an accepted agreement](#amend-an-accepted-agreement).
5. Stop and restart the local server with the original data directory. Sign in as Daniel, reopen the current baseline and inspect the earlier kickoff and receipt from history. [Back up and restore](#back-up-and-restore).

## Bundled assets

Fictional local identities and account names live in [examples/workspaces.json](examples/workspaces.json). DM Sans and Instrument Serif are distributed under the SIL Open Font License. Their license texts accompany the font files in [handoff/static/handoff/fonts](handoff/static/handoff/fonts).

## Draft and evidence walkthrough

1. Sign in as the solutions engineer, open a workspace and choose **Create handoff**. Enter the opportunity or CRM reference and choose **Save draft**. Missing deal details link back to the editor. Search the workspace by customer account, opportunity or external ID to reopen it.
2. Use **Edit deal details** to assign registered members. Choose customer reviewers and viewers from the deal's customer account. The handoff owner and an assigned workspace administrator can manage the team. Assigned internal contributors can record deal context and evidence. Assigned implementation leads can inspect the draft. Guest review uses shared versions.
3. Choose **Capture evidence**. Select the artifact type, enter its origin and exact locator, choose quotation or observation, and paste the private capture. For POC evidence enter the criterion, expected and observed results, and status. Engineers can write a separate customer-shareable excerpt. The app retains the local capture if an external source goes offline.
4. Open **Add source revision** on an evidence page to save a new capture. The **Source revisions** list reopens each original locator and excerpt. If another person saves a change first, reopen the current revision before editing again.

The **Cedar invoice integration** example in Northline contains the discovery transcript at 18:42, POC worksheet row 12 and both revisions of the SOW at clause 4.1. The fictional source material is included in [cedar-evidence.json](examples/cedar-evidence.json).

## Resolve the Cedar scope

1. As Maya, open **Cedar invoice integration → Scope matrix → Check readiness**. R-17 links the transcript, the POC and SOW revision 2. Expand each reference to inspect the private capture. The material conflict records the two competing statements. **Unresolved items** filters the requirements that need attention.
2. From the deal, **Capture evidence** of type **Clarification**. In this fictional example Daniel obtained written confirmation on 2026-04-14 from Northline's commercial owner and Priya. Enter the origin, date, locator and private text, then publish the agreed wording in **Customer-shareable excerpt**. Use “Nightly export of up to 500 invoices. Near-real-time sync is excluded.”
3. In the matrix, **Edit R-17**. Choose **In scope**, assign Maya, explain the nightly 500-invoice limit and add the clarification to its supporting sources. Keep the original references selected. **Resolve conflict** with the decision, date, responsible parties and clarification revision. Add an **Exclusion** scope note for near-real-time sync.
4. **Add criterion** to R-17. For AC-17 stage 500 representative invoices by 01:00 UTC, run the nightly export and compare source and destination invoice IDs. Pass when all 500 unique IDs appear exactly once by 02:00 UTC and totals match. Choose Daniel as verification owner. **Edit POC disposition** to map the worksheet to AC-17. A POC can instead carry a documented reason for exclusion.
5. **Add scope note or obligation** and select **Dependency** and **Open**. Assign Priya the action of providing representative invoice data before user acceptance testing. Record that verification cannot start without those data. The matrix also supports risks, assumptions, product gaps, exceptions and workarounds.
6. **Edit outcome and go-live**. State that go-live requires passing AC-17 with Cedar's representative data. Select AC-17 and the data dependency, save, and **Check readiness**. The check reports the current draft revision and links each outstanding blocker directly to its field.

## Review the agreement

1. Maya can open **Preview customer view** before submission. Choose **Submit for internal review** on the deal or readiness page. A blocked submission links to the affected fields. Once submitted, the numbered candidate preserves the shared agreement and the internal evidence together.
2. In a separate browser profile, sign in as Daniel. Open **Northline → Review queue**, select the version, and expand its frozen source revisions. Choose **Approve v1 for customer review** to issue local invitations.
3. In a third browser profile, sign in as Priya. Open the invitation in **Northline** or its **Review queue**. Read the exclusions, data dependency, acceptance criteria and go-live definition. Choose **Acknowledge v1 in full** to accept. Both decision receipts then appear on the version, and the workspace links to its current baseline.
4. Either named reviewer can instead use **Request an item change**, choose an item and give a reason. The owner can read the decision on the retired version, correct the reopened draft and submit a fresh candidate. **Withdraw or reassign review** also retires that version. Both named reviewers act again on the replacement.
5. The owner or delivery lead can use **Customer invitations** on the version to renew or revoke access. A link lasts seven days and requires its assigned local account. Invited viewers can read the shared agreement. Renewal gives the same reviewer a fresh link to the same version. These local invitations appear in the application without an email service.

## Amend an accepted agreement

1. As Maya, open **Current baseline · v1 → Start a change request**. Select R-17 and AC-17, explain Cedar's request to raise the nightly limit from 500 to 2,000, and describe the expected scope, timing or effort impact. Both reviewers will see these entries. Choose **Create amendment draft**.
2. In **Scope matrix**, update R-17's rationale to describe the new limit. On AC-17, update the operating conditions and pass condition from 500 to 2,000. Capture any new supporting evidence and link its revision to R-17. Previously captured statements keep their original wording. To propose removing an obsolete requirement, criterion or note, open its editor and use **Remove … from this draft**.
3. Inspect **Preview customer view → Changes from v1** and submit for internal review. The handoff list still identifies v1 as current. Daniel can read the internal comparison, while Priya's comparison contains shared scope and published evidence. Their decisions apply to the frozen successor.
4. After Priya acknowledges the successor, **Current baseline** opens v2. Use **Versions** on the handoff to reopen v1, its original scope and decision receipts. A conflicting draft save identifies the winning revision. Reopen the current revision, compare your unsaved values and reapply the edits that are still needed.


## Delivery and kickoff

1. Sign in as Daniel and open **Current baseline → Delivery package**. Read the agreement preview and both approval receipts. Choose **Generate delivery package**, then **Download package**. An assigned project manager can also generate the files. People with live access to this version can read its generated shared files.
2. Unzip the package in a delivery folder outside the repository (or in the ignored `exports/` folder). Open `handoff-<id>-v<number>.md` in a Markdown viewer. The adjacent UTF-8 JSON uses schema version 1. Each requirement contains its criteria, obligations and approved evidence references. Go-live and POC records reference those items by stable ID. The contract ID distinguishes snapshots and the local link rechecks access when opened. Compare the fictional Cedar files from a completed local workflow. [Markdown agreement](examples/cedar-delivery/handoff-1-v1.md) · [JSON agreement](examples/cedar-delivery/handoff-1-v1.json)
3. In **Verify saved agreement**, Daniel selects the saved JSON, enters the delivery folder or repository reference, and chooses **Confirm receipt**. Verification matches the exact file bytes by SHA-256 against this version’s generated export. Repeating the same confirmation returns its original receipt. Each accepted version has its own export and delivery status.
4. Enter the actual kickoff date (UTC) on the version used and choose **Record kickoff**. The date must fall within that version’s accepted period and on or before today. **Handoff history** lists events in chronological order and links to their agreements. To open the v1 kickoff after accepting v2, follow **Open v1 agreement** on the kickoff event. Guest history follows live version invitations and displays shared events.

## Evidence retention

A workspace administrator opens **Evidence retention**, sets the raw capture retention period in days and chooses **Save retention settings**. A blank period keeps captures until manual removal. **Remove expired raw captures** applies the saved period to existing captures across the workspace. Run it when processing expired material.

For a specific assigned handoff, open the exact evidence revision and expand **Remove source material**. **Raw capture only** purges the captured quotation or observation, private link and POC capture values. Source identification, locator, capture time and dated removal markers preserve provenance. **Raw and published text** also replaces its published excerpt in the draft and historical agreements. The operation scrubs verbatim copies in attached scope, review and history records. An affected shared package must be generated again. Its earlier digest and receipt remain traceable, and the prior file cannot verify against the newly generated export.

Copies in delivery folders and older backups require separate handling by their custodians. Before restoring an older backup into use, reapply removals made since that backup and verify historical access.

## Back up and restore

From the repository root, create a consistent SQLite backup while the application is running. Use a new destination filename for each backup. Keep backups private.

```sh
mkdir -p -m 700 backups
.venv/bin/python manage.py backup_handoff backups/handoff.sqlite3
```

Stop the server with Ctrl+C and run the original start command to reopen the same live database. To inspect an independent restore, create a fresh directory and copy the backup into it before starting the app. Run the following commands together in the same shell.

```sh
restore_dir=$(mktemp -d)
cp backups/handoff.sqlite3 "$restore_dir/db.sqlite3"
HANDOFF_DATA_DIR="$restore_dir" .venv/bin/python manage.py migrate
HANDOFF_DATA_DIR="$restore_dir" .venv/bin/python manage.py runserver --insecure 127.0.0.1:8000
```

Sign in again. The fresh directory receives its own signing key. Inspect the pending draft, current and prior versions, decision and delivery receipts, and kickoff history. Recheck the customer invitation and sign in with a second workspace account to verify its access boundary. Use the original loopback host and port for links embedded in previously saved files.
