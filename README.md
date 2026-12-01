# Technical Handoff Contract

Technical Handoff Contract is a local workspace for agreeing what a customer will receive before implementation starts. Sign in with a separate identity for each participant. Workspace administrators manage internal team roles and customer accounts.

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

Choose **Create an account**, register a local username and password, then select **Create workspace**. The new workspace opens its handoff list. Return to **Workspaces** in the breadcrumb to switch between teams.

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
./scripts/check-phase 01
./scripts/check
```

The full suite includes a real Chromium workflow. A test failure, skip or empty suite fails the check. Tests use a separate temporary database.

## Bundled assets

Fictional local identities and account names live in [examples/workspaces.json](examples/workspaces.json). DM Sans and Instrument Serif are distributed under the SIL Open Font License. Their license texts accompany the font files in [handoff/static/handoff/fonts](handoff/static/handoff/fonts).
