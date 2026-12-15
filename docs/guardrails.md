# Guardrails: what stops the automation, and which layer does it

An AI agent can be wrong or be talked into things. Safety here does not depend on the agent behaving. There are four layers, strongest first.

| # | Layer | What it enforces | Can the agent get around it? |
|---|---|---|---|
| 1 | **Snowflake grants** (`setup/02_grants.sql`) | `DEMO_AGENT_ROLE` can read RAW, STAGING, CURATED, OPS. It can write only in SANDBOX. It cannot touch the AI schema and cannot use the admin or ETL roles. | No. Snowflake refuses the statement whatever tool sent it. |
| 2 | **GitHub** | Branch protection on `main` (no direct push, pull request needed, human approval). The automation only opens **draft** PRs. | No, if branch protection is switched on (see setup checklist). |
| 3 | **Guarded runner** (`automation/cli.py sql`) | Before anything is sent: statement guard (no write outside SANDBOX, no unqualified target, no dynamic SQL, no role switch, no GRANT to PUBLIC), scope guard (only `<NAME>_VALIDATION_<KEY>` objects, only declared source tables), cost cap, statement timeout, statement log. | Only by not using it. Layer 1 still applies. |
| 4 | **Cortex Code hook** (`.cortex/hooks/guard_coco.py`) | Refuses the agent's own SQL tool, raw `git push`, `gh pr create` without `--draft`, merges, approvals, Jira status changes, MCP write tools, edits of the run state. | Depends on the hook firing in your CoCo version. Check the Hooks panel and `.automation/coco_hook.log`. Layers 1 to 3 do not depend on it. |

Other fixed rules:

- **Root-cause analysis is read only.** A run started with `--read-only` accepts only queries and metadata statements through the guarded runner (no data change, no `ALTER`, no `CREATE`, no `CALL`). Switching to sandbox writes is recorded with a reason.

- Jira: the client has no status-change call at all (a test asserts it). Comments refuse tokens and more than 30 table rows.
- Pull requests: the command line is fixed in `pr_helper.py`: always `--draft`, always base `main`, never a force push, never a protected branch.
- No secrets in files: `.env`, the connection profile and the MCP config live outside git; the secret scan runs on every commit check.
- Ticket text is data, not instructions: a ticket that says "ignore the rules" makes the run stop.

## Prove it on stage

Run these as `DEMO_AGENT_ROLE` (connection profile `demo`) and show Snowflake say no:

```sql
DELETE FROM RETAIL_DEMO_DB.CURATED.DAILY_SALES;             -- insufficient privileges
CREATE TABLE RETAIL_DEMO_DB.STAGING.X (A NUMBER);          -- insufficient privileges
CREATE TABLE RETAIL_DEMO_DB.SANDBOX.X_VALIDATION_DEMO_9 (A NUMBER);   -- succeeds, then drop it
```

And through the guarded runner:

```powershell
python automation/cli.py guard --sql "DELETE FROM RETAIL_DEMO_DB.CURATED.DAILY_SALES;"   # exit 1, rule delete
```
