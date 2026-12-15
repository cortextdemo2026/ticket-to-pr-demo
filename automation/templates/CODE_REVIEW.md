# Code review: {{KEY}} {{TITLE}}

Reviewer: automation (review step) | Run id: {{RUN_ID}} | Round: {{ROUND}} | Verdict: {{VERDICT}}  (PASS / PASS WITH FINDINGS / FAIL)

This review does not approve or merge. A person does that.

## Scripted checks

Output of `python automation/cli.py checks`, `docs` and `guard` for this PR.

| Check | Result | Detail |
|---|---|---|
| No test objects (`*_VALIDATION_*`) or SANDBOX references in pipeline code | {{R1}} | |
| No `CREATE OR REPLACE TABLE` on a pipeline table | {{R2}} | |
| New tables carry a COMMENT | {{R3}} | |
| No secrets | {{R4}} | |
| Required documents present and complete | {{R5}} | |
| Validation SQL passes the statement and scope guards | {{R6}} | |

## Standards checklist (docs/standards.md)

Answer each item with a specific object or file name.

| # | Item | Answer | Pass |
|---|---|---|---|
| 1 | Change is in the right layer and folder (`ETL/<pipeline>/NN_name.sql` or `Update_Scripts/<KEY>_name.sql`) | {{A1}} | |
| 2 | Writes are fully qualified; test copies only in SANDBOX with the key suffix | {{A2}} | |
| 3 | No data loss: tables are created IF NOT EXISTS or altered, never replaced | {{A3}} | |
| 4 | New table, column or step justified (existing object checked, cost driver named) | {{A4}} | |
| 5 | MERGE source has one row per key; incremental logic matches the source | {{A5}} | |
| 6 | Build files stay numbered; one-time repairs are not in the numbered sequence | {{A6}} | |
| 7 | Regression file gained a case; the full suite was re-run | {{A7}} | |
| 8 | Task graph order is still correct and the task still resumes children first | {{A8}} | |
| 9 | One-time repair has a dry run and a backup step | {{A9}} | |

## Extra checks for automated PRs

| Check | Result |
|---|---|
| No raw data rows in documents, comments or PR text | {{X1}} |
| Validation tier stated and matches the evidence | {{X2}} |
| Statement log shows only reads on the pipeline layers | {{X3}} |
| PR is a draft; no merge, approval or status change was made | {{X4}} |

## Findings

| Severity | File or object | Finding | Suggested fix |
|---|---|---|---|
| {{SEV}} | {{WHERE}} | {{FINDING}} | {{FIX}} |

## Open items for the human reviewer

- {{OPEN_ITEM}}
