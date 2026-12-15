# ticket-to-pr-demo

A small retail orders pipeline on Snowflake, and an automation that takes a Jira story and produces a tested, reviewed **draft** pull request, with a human making the final call.

Three things to see:

1. **A data pipeline built as a Snowflake task graph**, from a Jira story: ingest, clean and merge, daily sales, data-quality checks.
2. **A Snowflake Cortex Agent**, from a Jira story, that answers business and operations questions from governed semantic views.
3. **Root-cause analysis of a silent data defect**: no task fails, revenue is 100 times too high, and the automation finds the cause, fixes the pipeline and prepares the repair.

## Layout

| Path | What |
|---|---|
| `setup/` | Scripts that build the Snowflake environment only (roles, warehouses, database, schemas, grants, the simulated order system) and tear it down |
| `ETL/orders_pipeline/`, `AI/` | Empty at the start. The pipeline and the agent are built live from the Jira stories and arrive through pull requests |
| `reference/` | The finished solution (pipeline, agent, backfill). A fallback only |
| `demo_scripts/` | Scripts used live on stage (trigger the incident) |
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

```mermaid
flowchart TD
    USER(["User"])

    subgraph LAPTOP["Laptop"]
        COCO["Snowflake Cortex Code Desktop<br/>skill ticket-to-pr, hook, profile demo"]
        CLI["automation/cli.py<br/>gates, SQL guard, run state, log"]
    end

    JIRA[("Jira Cloud<br/>project DEMO")]
    GH[("GitHub repo<br/>main protected")]

    subgraph SF["Snowflake free trial: RETAIL_DEMO_DB"]
        direction LR
        PIPE["Pipeline task graph<br/>RAW, STAGING, CURATED, OPS<br/>read only for the agent"]
        SBX["SANDBOX<br/>validation copies only"]
        AGENT["Cortex Agent<br/>semantic views"]
    end

    REV(["Human reviewer"])

    USER -->|"1 work ticket DEMO-n"| COCO
    COCO ==>|"2 every command"| CLI
    COCO -.->|"read ticket (MCP)"| JIRA
    COCO -.->|"read PRs (MCP)"| GH
    CLI -->|"3 claim, comment, labels"| JIRA
    CLI -->|"4 guarded SQL<br/>writes only SANDBOX"| SBX
    PIPE -.->|"sample"| SBX
    AGENT -.->|"answers from"| PIPE
    CLI -->|"5 push branch,<br/>draft PR + docs"| GH
    GH -->|"6 review"| REV
    REV -->|"7 merge, admin deploys"| PIPE

    classDef user fill:#f6f8fa,stroke:#57606a,color:#1b1f23
    classDef coco fill:#e0f4fb,stroke:#0b7bb5,color:#0b4f73
    classDef cli fill:#fff7e6,stroke:#c2410c,color:#7c2d12
    classDef jira fill:#e8f0fe,stroke:#0052cc,color:#0b3a8c
    classDef snow fill:#ffffff,stroke:#0b7bb5,color:#0b4f73
    classDef sandbox fill:#ecfdf3,stroke:#15803d,color:#14532d
    classDef gh fill:#f6f8fa,stroke:#24292f,color:#24292f
    classDef rev fill:#fff1f2,stroke:#be123c,color:#881337
    class USER user
    class COCO coco
    class CLI cli
    class JIRA jira
    class PIPE,AGENT snow
    class SBX sandbox
    class GH gh
    class REV rev
```

Slide version: `docs/architecture.png`. Detail: `docs/architecture.md`.



```text
Jira story (In Progress, label agent-eligible)
  S1 intake and dedupe -> S2 readiness gate -> S3 impact analysis -> S4 implement
  -> S5 validate in the SANDBOX schema (pipeline layers read only) -> S6 documents
  -> S7 review loop -> S8 commit, push, DRAFT PR, Jira comment -> S9 report
A person reviews, approves and merges.
```
