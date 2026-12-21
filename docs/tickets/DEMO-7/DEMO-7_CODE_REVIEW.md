# Code review: DEMO-7 Record each source file that lands

Reviewer: automation (review step) | Run id: r-3233471e | Round: 1 | Verdict: PASS

This review does not approve or merge. A person does that.

## Scripted checks

Output of `python automation/cli.py checks`, `docs` and `guard` for this PR.

| Check | Result | Detail |
|---|---|---|
| No test objects (`*_VALIDATION_*`) or SANDBOX references in pipeline code | PASS | `checks` returns `[]`; `ETL/file_receipt/*.sql` has no `*_VALIDATION_*` or `SANDBOX` reference |
| No `CREATE OR REPLACE TABLE` on a pipeline table | PASS | `OPS.FILE_RECEIPT` uses `CREATE TABLE IF NOT EXISTS`; only the procedure uses `CREATE OR REPLACE` |
| New tables carry a COMMENT | PASS | `OPS.FILE_RECEIPT` has `COMMENT = 'One row per source file that has landed. Written by OPS.SP_RECORD_FILE'` |
| No secrets | PASS | No credentials or tokens in any new file |
| Required documents present and complete | PASS | `docs --key DEMO-7` returns `[]` for VALIDATION.md and KNOWLEDGE.md |
| Validation SQL passes the statement and scope guards | PASS | All `cli.py sql` calls in `.automation/runs/DEMO-7/` returned `"blocked": false` with no violations |

## Standards checklist (docs/standards.md)

| # | Item | Answer | Pass |
|---|---|---|---|
| 1 | Change is in the right layer and folder (`ETL/<pipeline>/NN_name.sql` or `Update_Scripts/<KEY>_name.sql`) | `ETL/file_receipt/01_file_receipt.sql` and `ETL/file_receipt/90_regression.sql`, matching the ticket's Technical Details | Yes |
| 2 | Writes are fully qualified; test copies only in SANDBOX with the key suffix | All statements use `RETAIL_DEMO_DB.OPS....` or `RETAIL_DEMO_DB.SANDBOX....`; sandbox objects named `FILE_RECEIPT_VALIDATION_DEMO_7` / `SP_RECORD_FILE_VALIDATION_DEMO_7` | Yes |
| 3 | No data loss: tables are created IF NOT EXISTS or altered, never replaced | `OPS.FILE_RECEIPT` uses `CREATE TABLE IF NOT EXISTS`; the procedure (not data) uses `CREATE OR REPLACE`, which is allowed | Yes |
| 4 | New table, column or step justified (existing object checked, cost driver named) | `DEMO-7_KNOWLEDGE.md` section "New table, column or step": `RAW.SOURCE_SIMULATOR_CONFIG` checked, one row/day growth named | Yes |
| 5 | MERGE source has one row per key; incremental logic matches the source | `USING (SELECT :P_FILE_NAME ...)` is a single-row literal selection, one row per `FILE_NAME` by construction | Yes |
| 6 | Build files stay numbered; one-time repairs are not in the numbered sequence | New pipeline folder `ETL/file_receipt/` follows `01_`/`90_` numbering; no one-time repair in this ticket | Yes |
| 7 | Regression file gained a case; the full suite was re-run | `ETL/file_receipt/90_regression.sql` is new with test T1; it is the only test for this new pipeline, run against the sandbox copy (tier 1) | Yes |
| 8 | Task graph order is still correct and the task still resumes children first | Not applicable; this ticket adds no task | Yes |
| 9 | One-time repair has a dry run and a backup step | Not applicable; this ticket is not a repair | Yes |

## Extra checks for automated PRs

| Check | Result |
|---|---|
| No raw data rows in documents, comments or PR text | PASS — only counts/row counts (10, 12, 2) and test names appear |
| Validation tier stated and matches the evidence | PASS — tier 1 stated in `run status` and `DEMO-7_VALIDATION.md`, matching the sandbox-only statement log |
| Statement log shows only reads on the pipeline layers | PASS — no pipeline-layer table was read or written; every statement is in `SANDBOX` (or references `OPS` only in comment text) |
| PR is a draft; no merge, approval or status change was made | PASS — PR not yet opened at review time; Jira status untouched throughout the run |

## Findings

| Severity | File or object | Finding | Suggested fix |
|---|---|---|---|
| none | - | - | - |

## Open items for the human reviewer

- Confirm `SOURCE_SYSTEM` and `BATCH_DATE` are always supplied together with `ROW_COUNT` in the same call (see `DEMO-7_KNOWLEDGE.md` assumptions).
- After merge: deploy `ETL/file_receipt/01_file_receipt.sql` as `DEMO_ETL_ROLE`, then run `ETL/file_receipt/90_regression.sql` and confirm T1 is PASS against the real `OPS.FILE_RECEIPT`.
