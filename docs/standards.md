# Pipeline standards

The rules every change to this repository follows. The ticket automation, the reviewer and a person all use the same list.
Scripts enforce what can be checked mechanically (`python automation/cli.py checks`); the reviewer judges the rest.

## 1. Layers and folders

| Schema | Holds | Who writes |
|---|---|---|
| `RAW` | Rows and files exactly as the source sent them, all text | pipeline (`DEMO_ETL_ROLE`) |
| `STAGING` | Typed, cleaned, one row per business key | pipeline |
| `CURATED` | Business aggregates the reports and agents read | pipeline |
| `OPS` | Procedures, tasks, run log, data-quality results | pipeline |
| `AI` | Semantic views and the Cortex Agent | admin (a person deploys after the merge) |
| `SANDBOX` | Throwaway validation copies | ticket automation only |

- Recurring pipeline code lives in `ETL/<pipeline>/NN_name.sql`, run in number order.
- Semantic views and agents live in `AI/NN_name.sql`, deployed by a person as `DEMO_ADMIN`.
- One-time repairs live in `Update_Scripts/<KEY>_<name>.sql`, never in the numbered sequence.
- Every story carries a **Technical Details** section with the names to build. The build uses exactly those names; a deviation is written in `KNOWLEDGE.md`.
- Documents live in `docs/tickets/<KEY>/<KEY>_<TYPE>.md`.

## 2. Test objects and the sandbox

- The ticket automation may only create, change or drop objects (tables, views, semantic views, agents, procedures, tasks, streams, stages) in `RETAIL_DEMO_DB.SANDBOX`, and every one is named `<NAME>_VALIDATION_<KEY>` (for `DEMO-2`: `ORDERS_CLEAN_VALIDATION_DEMO_2`).
- Committed pipeline code never mentions `*_VALIDATION_*` objects or the `SANDBOX` schema. (check: `test-object`, `sandbox-reference`)
- Every write statement uses a fully qualified name (`RETAIL_DEMO_DB.<SCHEMA>.<OBJECT>`), so a leftover `USE SCHEMA` can never decide where it lands.
- Validation clones or samples a table first and tests on the copy. It is cleaned up (`cli.py cleanup`) when validation ends.

## 3. Never replace data

- A pipeline table is created with `CREATE TABLE IF NOT EXISTS` and changed with `ALTER TABLE`. `CREATE OR REPLACE TABLE` drops the data and the grants. (check: `replace-table`)
- `CREATE OR REPLACE` is fine for procedures, views, tasks and file formats.
- A task graph is edited with the root suspended, and resumed children first, root last.

## 4. Naming and comments

- Tables, columns and procedures use `UPPER_SNAKE_CASE`. Procedures start with `SP_`, tasks with `T_`.
- Every permanent table has `COMMENT = '...'` saying what it holds and which step builds it. (check: `table-comment`)

## 5. A new table, column or step needs a reason

Before adding one, name: the existing object you checked, the cost driver (rows, refresh frequency, warehouse time), and why it cannot be derived from what exists. `KNOWLEDGE.md` carries the answer. If you cannot answer, stop and ask on the ticket.

## 6. Incremental loads and MERGE

- Loads are incremental: `COPY INTO` remembers files, streams capture new rows.
- A MERGE source has exactly one row per key (`QUALIFY ROW_NUMBER() OVER (PARTITION BY <key> ...) = 1`).
- A step is safe to run twice and gives the same result.

## 7. Numbered build files

`01_tables.sql` then `02_procedures.sql` then `03_tasks.sql`; `90_regression.sql` last. New work appends a file or section; it does not renumber. One-time work is a separate script with a dry-run query and a backup step before any `UPDATE` or `DELETE`.

## 8. Regression

`ETL/<pipeline>/90_regression.sql` is one read-only query with one row per invariant (PASS or FAIL). A change adds at least one test that would have failed before the change, keeps all earlier tests, and the full file is re-run.

## 9. Documents per ticket

| File | When | Layout |
|---|---|---|
| `<KEY>_VALIDATION.md` | always | Title / Date / User, Problem statement, Goal, Validation details (1 analysis, 2 sample query, 3 `Status: PASSED|FAILED|NOT RUN`, 4 conclusion), Final summary, "No PROD writes performed" |
| `<KEY>_KNOWLEDGE.md` | always | what changed, why, decisions, section 5 answers, gotchas |
| `<KEY>_ROOT_CAUSE.md` | bug tickets | Problem Details, ROOT_CAUSE Details, Debugging Details, Conclusion |
| `<KEY>_CODE_REVIEW.md` | added by the review step | scripted checks, this checklist, findings |

Counts and aggregates only. Never paste data rows into documents, PR text or Jira comments. (check: `docs-raw-data`)

## 10. Root-cause analysis changes nothing

- Analysis of a defect is read only. The run is started with `--read-only`, and the guarded runner then refuses anything except queries and metadata statements: no data change, no `ALTER`, no `CREATE` (not even a temporary table or a sandbox copy), no `CALL`, no `EXECUTE TASK`, no `COPY`, no `GRANT`.
- The switch to sandbox writes (`run mode --mode sandbox-write --reason ...`) is allowed only after the readiness gate, needs a reason, and is recorded with its time in the run state.
- The data repair for a defect is a separate script in `Update_Scripts/`, with a dry-run query and a backup step. The automation never runs it.

## 11. Names for everything else

| Item | Pattern | Example |
|---|---|---|
| Branch | `demo/<KEY>-<slug>` | `demo/DEMO-3-fix-eu-currency-units` |
| Commit | `<KEY>: <summary>` | `DEMO-3: convert USD_CENTS to dollars in the clean step` |
| PR title | `[<KEY>] <summary>` (draft) | `[DEMO-3] Convert USD_CENTS to dollars in the clean step` |
| Frozen key table | `KEYS_VALIDATION_<KEY>` | `KEYS_VALIDATION_DEMO_3` |
| Sample copy | `<TABLE>_VALIDATION_<KEY>` | `ORDERS_CLEAN_VALIDATION_DEMO_3` |
| Repair backup | `<TABLE>_BKP_VALIDATION_<KEY>` | `ORDERS_CLEAN_BKP_VALIDATION_DEMO_3` |
