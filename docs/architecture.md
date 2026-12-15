# Architecture: Snowflake CoCo Desktop to Jira to Git PR

GitHub draws the diagram below from text. A picture for slides is in `architecture.png` (also `architecture.svg`).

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

## Reading the diagram

| Step | What happens |
|---|---|
| 1 | The user asks Cortex Code Desktop to work a Jira ticket (skill `ticket-to-pr`). |
| 2 | Every command that matters goes through `automation/cli.py`. The agent has no other route. |
| 3 | `cli.py` claims the ticket, posts one progress comment and sets labels. It cannot change the ticket status. |
| 4 | `cli.py` runs guarded SQL as `DEMO_AGENT_ROLE`. It reads the pipeline layers and writes only to `SANDBOX` copies. |
| 5 | `cli.py` pushes the ticket branch and opens a **draft** PR with the ticket documents. |
| 6 to 7 | A person reviews, approves and merges. An administrator deploys the change to the pipeline. |

Dotted lines are read-only paths (MCP servers, sampling, the agent reading the pipeline data). The thick line is every agent command.

Where the safety is: Snowflake grants on `DEMO_AGENT_ROLE` (it cannot write outside SANDBOX), GitHub branch protection, the guarded runner, and the Cortex Code hook. Details in `guardrails.md`.
