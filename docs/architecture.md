# Architecture: Snowflake CoCo Desktop to Jira to Git PR

![Architecture](architecture.png)

Files: `architecture.png` (for slides), `architecture.svg` (scalable). The Mermaid version below is the same flow for viewers that render Mermaid (GitHub does).

```mermaid

Snowflake Cortex CodeDesktopskill: ticket-to-prflowchart LR
    DEV(["Presenter<br/>asks in chat"])

    subgraph LOCAL["Laptop: C:\demo\ticket-to-pr-demo"]
        COCO["Snowflake Cortex Code Desktop<br/>skill: ticket-to-pr<br/>hook: guard_coco.py"]
        CLI["automation/cli.py<br/>S1-S9 gates, statement + scope guard,<br/>run state, statement log"]
    end

    JIRA[("Jira Cloud<br/>project DEMO<br/>stories, comments, labels")]

    subgraph SF["Snowflake free trial: RETAIL_DEMO_DB"]
        direction TB
        PIPE["Pipeline layers (read only for the agent)<br/>RAW, STAGING, CURATED, OPS<br/>task graph: export, ingest, clean, sales, DQ"]
        SBX["SANDBOX<br/>*_VALIDATION_KEY copies only"]
        AGENT["Cortex Agent + semantic views<br/>AI schema"]
    end

    GH[("GitHub repo<br/>main protected<br/>branch demo/KEY-slug")]
    REV(["Human reviewer<br/>approves and merges"])

    DEV -->|"1 Work ticket DEMO-n"| COCO
    COCO -.->|"2 read ticket<br/>MCP demo-jira, read only"| JIRA
    COCO ==>|"3 every command"| CLI
    CLI -->|"4 claim, progress comment, labels<br/>no status change"| JIRA
    CLI -->|"5 guarded SQL as DEMO_AGENT_ROLE<br/>reads layers, writes only SANDBOX"| SF
    PIPE -.->|"sample rows (counts only in docs)"| SBX
    CLI -->|"6 push ticket branch,<br/>open DRAFT PR + docs"| GH
    COCO -.->|"read PRs and files<br/>MCP demo-github, read only"| GH
    GH -->|"7 draft PR, VALIDATION / KNOWLEDGE /<br/>ROOT_CAUSE / CODE_REVIEW docs"| REV
    REV -->|"8 merge, then admin runs the change"| PIPE
    REV -.->|"PR link in Jira comment"| JIRA
    AGENT -.->|"answers questions from"| PIPE
```

## Reading the diagram

- **Solid thick arrow:** the only route for anything that matters. The agent runs every state-changing action through `cli.py`.
- **Dotted arrows:** read-only paths (MCP servers) and data lookups.
- **Where the safety is:** Snowflake grants on `DEMO_AGENT_ROLE` (cannot write outside SANDBOX), GitHub branch protection (a person must approve), the guarded runner, and the CoCo hook as a fourth layer. Details in `guardrails.md`.
- **What the human does:** reviews the draft PR and merges. Production deployment is a separate, manual step by an administrator.
