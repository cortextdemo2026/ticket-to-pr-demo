# ticket-to-pr-demo

A small retail orders pipeline on Snowflake, and an automation that takes a Jira story and produces a tested, reviewed **draft** pull request, with a human making the final call.

Three things to see:

1. **A data pipeline built as a Snowflake task graph**: source file, ingest, clean and merge, daily sales, data-quality checks.
2. **A Snowflake Cortex Agent** that answers business and operations questions from governed semantic views.
3. **Root-cause analysis of a silent data defect**: no task fails, revenue is 100 times too high, and the automation finds the cause, fixes the pipeline and prepares the repair.

## Layout

| Path | What |
|---|---|
| `setup/` | Scripts that build the whole Snowflake environment (roles, warehouses, database, grants, baseline data, semantic views, agent, the incident) and tear it down |
| `ETL/orders_pipeline/` | Tables, procedures, task graph, regression query |
| `Update_Scripts/` | One-time repair scripts (never run by the automation) |
| `automation/` | `cli.py` and its rules, templates and tests |
| `docs/standards.md` | The pipeline standards |
| `docs/guardrails.md` | What stops the automation from doing harm |
| `docs/demo/` | Jira stories, run of show, setup checklist |
| `docs/tickets/<KEY>/` | Documents the automation writes per ticket |
| `tools/` | Key pair, connection profile and MCP configuration helpers, scrub check |
| `.snowflake/cortex/skills/` | The `ticket-to-pr` skill for Cortex Code (Cursor pointer in `.cursor/skills/`) |

## Start

Follow `docs/demo/setup_checklist.md`. Open a PowerShell window in this folder and run `.\start-demo-shell.ps1` first; it keeps everything in this demo separate from any other account or tool configuration on the computer.

## Tests

```powershell
python -m unittest discover -s automation/tests -p "test_*.py"
python -m unittest discover -s tests -p "test_*.py"
python tools/scrub_check.py
```

## How a ticket becomes a PR

Diagram: `docs/architecture.md` (Snowflake CoCo Desktop, Jira, GitHub PR, Snowflake).

```text
Jira story (In Progress, label agent-eligible)
  S1 intake and dedupe -> S2 readiness gate -> S3 impact analysis -> S4 implement
  -> S5 validate in the SANDBOX schema (pipeline layers read only) -> S6 documents
  -> S7 review loop -> S8 commit, push, DRAFT PR, Jira comment -> S9 report
A person reviews, approves and merges.
```
