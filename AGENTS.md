# AGENTS.md: ticket-to-pr-demo

Context for any AI coding agent (Cortex Code, Cursor, others) working in this repository.

## What this repository is

A small retail orders data pipeline on Snowflake, plus an automation that turns a Jira story into a reviewed **draft** pull request.

- `setup/`: numbered scripts that build the Snowflake environment from nothing (roles, warehouses, database, schemas, grants, the simulated order system) and `99_teardown.sql` that removes it.
- `ETL/orders_pipeline/` and `AI/`: built from the Jira stories (DEMO-1 pipeline, DEMO-2 agent). Empty until a story is merged.
- `reference/`: the finished solution, a fallback only. Do not copy from it unless the user asks.
- `automation/`: the ticket-to-PR scripts (`cli.py`), their rules, templates and tests.
- `docs/standards.md`: the pipeline standards. `docs/guardrails.md`: what stops the automation.

## Shared values

```text
SNOWFLAKE_DATABASE=RETAIL_DEMO_DB
SNOWFLAKE_AGENT_ROLE=DEMO_AGENT_ROLE        (the only role the ticket automation uses)
SNOWFLAKE_AGENT_WAREHOUSE=DEMO_AGENT_WH
SNOWFLAKE_CONNECTION_PROFILE=demo
PROTECTED_SCHEMAS=RAW, STAGING, CURATED, OPS, AI   (read only for the automation)
WRITE_SCHEMA=SANDBOX                               (objects named <NAME>_VALIDATION_<KEY>)
BASE_BRANCH=main
JIRA_PROJECT=DEMO
```

## Skills

| Skill | When to load |
|---|---|
| `ticket-to-pr` (`.snowflake/cortex/skills/ticket-to-pr/SKILL.md`; Cursor pointer in `.cursor/skills/`) | Working a Jira ticket end to end, or reviewing an automation-opened PR |

Read `docs/standards.md` before changing anything under `ETL/` or `Update_Scripts/`.

## Rules that never bend

1. All Snowflake SQL goes through `python automation/cli.py sql --key <KEY> --file <file>`. No other SQL route.
2. Only pull request creation is `cli.py pr-create`; PRs are drafts into `main`. Never push to `main`, never merge, never approve.
3. Never change a Jira ticket status. Comments and the three labels only, through `cli.py jira ...`.
4. No raw data rows and no secrets in any file, comment or PR text.
5. A script that exits non-zero is a stop: fix the cause it names. Never edit `.automation/` by hand.
