# Setup checklist

Everything is new: a new Snowflake trial account, a new Jira site, a new GitHub repository, new tokens. Nothing here uses any other account or any other tool configuration on the computer. Work in order. Tick as you go.

## 0. Rules for the day

- Use `C:\demo\ticket-to-pr-demo` only. Open a PowerShell window and run `.\start-demo-shell.ps1` first in every new window; it points Snowflake, Git and GitHub tooling at `C:\demo\home` and removes other tokens from that window.
- Tokens go into `.env` (git-ignored) or the tool's own sign-in. Never into a chat, a file in git or a screenshot.
- Before each commit: `python tools/scrub_check.py` (exit 0) and both test suites.

## 1. Snowflake trial (about 15 minutes)

- [ ] Sign up with a new email. A plain self-service trial has **all AI features switched off** (Cortex Agents, AI functions, CoCo). Either add a credit card on the trial (Admin, Billing; the free credits are kept) or sign up through the dedicated Cortex Code trial (https://signup.snowflake.com/cortex-code, about $400 credit of which $40 is CoCo inference). Choose a US region (this demo used AWS US West 2). Note the **account identifier** (`<orgname>-<accountname>`, account menu, "Copy account identifier").
- [ ] Check AI works: `SELECT AI_COMPLETE('llama3.1-8b', 'Say hello in five words.');` returns text. (`SNOWFLAKE.CORTEX.COMPLETE` is blocked on new accounts; do not use it.)
- [ ] Sign in to Snowsight as the first user (your trial admin, role `ACCOUNTADMIN`). Note: a user created with a lower case name must be written in double quotes in SQL (`"myuser"`).
- [ ] Run `setup/00_roles_and_warehouses.sql`, then `01` and `02`, as `ACCOUNTADMIN`. Nothing to edit: `00` uses the signed-in user.
- [ ] Key pair for the automation: `python tools/make_keypair.py` (in the demo shell). It writes the private key outside the repo and prints the public key. Put the public key into `setup/04_automation_user.sql` (replace `<PUBLIC_KEY>`) and run it as `ACCOUNTADMIN`: it creates the key-only user `DEMO_AUTOMATION` with only `DEMO_AGENT_ROLE`. `DESC USER` must show a `RSA_PUBLIC_KEY_FP` starting `SHA256:`. Do not commit the edited file.
- [ ] Fill in `.env`: `DEMO_SNOWFLAKE_ACCOUNT`, `DEMO_SNOWFLAKE_USER` (your own login), `DEMO_SNOWFLAKE_AUTOMATION_USER=DEMO_AUTOMATION`, `DEMO_SNOWFLAKE_PRIVATE_KEY_FILE`.
- [ ] `python tools/make_connection.py` writes the profile `demo` (user `DEMO_AUTOMATION`, role `DEMO_AGENT_ROLE`). Use it only through `cli.py`.
- [ ] `setup/03_source_system.sql` as `DEMO_ETL_ROLE` in Snowsight (the simulated order system). Check as `DEMO_ETL_ROLE`: one stage, one file format, one procedure, one suspended task.
- [ ] Test the automation login: `python automation/cli.py run init --key DEMO-0 --title "connection test"`, then `python automation/cli.py sql --key DEMO-0 --sql "SELECT CURRENT_ROLE(), CURRENT_WAREHOUSE()"` shows `DEMO_AGENT_ROLE`. (`.automation/` is git-ignored; delete `.automation/runs/DEMO-0` afterwards.)

## 2. GitHub (about 10 minutes)

- [ ] New GitHub account or a new empty repository on a personal account: `ticket-to-pr-demo`, private for now.
- [ ] Fine-grained personal access token for that repository only: Contents (read and write), Pull requests (read and write), Metadata (read). Short expiry (7 days). Put it in `.env` as `DEMO_GITHUB_TOKEN`; put `owner/name` in `DEMO_GITHUB_REPO`.
- [ ] Repository settings: protect `main` (require a pull request, require one approval, no force push, no deletion). Do not make yourself an exception.
- [ ] First push (from the demo shell): `git remote add origin https://github.com/<owner>/ticket-to-pr-demo.git` then `git push -u origin main`.
- [ ] Install `gh` login for the demo only (the shell sets `GH_CONFIG_DIR`): `gh auth login`.

## 3. Jira Cloud (about 10 minutes)

- [ ] Free Jira Cloud site with a new email: `https://<site>.atlassian.net`.
- [ ] Project key `DEMO` (company-managed or team-managed, both work). Workflow must have a status named **In Progress**.
- [ ] API token: account settings, Security, Create API token (label `ticket-to-pr-demo`). In `.env`: `DEMO_JIRA_URL`, `DEMO_JIRA_EMAIL`, `DEMO_JIRA_API_TOKEN`, `DEMO_JIRA_PROJECT=DEMO`.
- [ ] Create the stories from `docs/demo/jira_stories.md` (each has a Technical Details section; keep it). Label `agent-eligible`.
- [ ] Check: `python automation/cli.py jira whoami` and `jira get --key DEMO-1`.

## 4. Cortex Code Desktop (about 10 minutes)

- [ ] Install CoCo Desktop and sign in with the trial account (browser login). If it keeps a single global sign-in, the demo machine should have only this account in it.
- [ ] MCP servers: `python -m venv C:\demo\home\venvs\mcp-atlassian`, then `C:\demo\home\venvs\mcp-atlassian\Scripts\pip install mcp-atlassian`, then `python tools/make_mcp_config.py`. Servers: `demo-jira` (read only) and `demo-github` (read-only header).
- [ ] Open the project folder `C:\demo\ticket-to-pr-demo` in CoCo. Confirm the skill `ticket-to-pr` and the hook settings from `.cortex/settings.json` are picked up (Hooks panel).
- [ ] Smoke test prompt: *Using the ticket-to-pr skill, run `jira whoami` and `intake --key DEMO-1` and tell me the action.*

## 5. First supervised run, then rehearsal

- [ ] DEMO-1 (pipeline) end to end, watching every step. Merge the PR, deploy the files as `DEMO_ETL_ROLE`, run the backfill and the regression file.
- [ ] DEMO-2 (agent) end to end. Merge, deploy as `DEMO_ADMIN`, ask the three questions as `DEMO_ANALYST_ROLE`.
- [ ] Run `demo_scripts/trigger_incident.sql`, then DEMO-3 (bug) end to end: read-only analysis, then the fix.
- [ ] If a live build fails: the fallback is `reference/` (the finished files). Rehearse using it once.
- [ ] Record a video of the full flow. Save screenshots.
- [ ] Reset between rehearsals: `demo_scripts/reset_pipeline.sql` as `DEMO_ETL_ROLE`, then `demo_scripts/reset_ai.sql` as `DEMO_ADMIN` (keeps the environment, removes what the stories build, puts the source back to normal). Move the Jira story back to Open.
- [ ] Teardown (`setup/99_teardown.sql`) and rebuild the environment once (`00` to `04`) to prove the scripts work from nothing.

## 6. After the event

- [ ] Delete the trial account or run `setup/99_teardown.sql`; revoke the GitHub token, the Jira API token; delete `C:\demo\home`.
