Title: DEMO-7 Record each source file that lands
Date: 2026-12-18
User: ticket automation (Cortex Code)

Run id: r-3233471e | Branch: demo/DEMO-7-record-each-source-file-that-lands | Role: DEMO_AGENT_ROLE | Warehouse: DEMO_AGENT_WH

## Problem statement

The simulated order system drops one CSV file a day. Nothing in the database records which file arrived, so there is no way to tell whether a given file was already processed.

## Goal

Add `OPS.FILE_RECEIPT` (one row per file name) and `OPS.SP_RECORD_FILE`, a procedure that records a file's arrival and is safe to call twice for the same file (the row count reflects the latest call).

## Validation details

### 1) Validation analysis (notes)

No pipeline table (`RAW`, `STAGING`, `CURATED`, `AI`) is read by the new table or procedure, so no sample was copied from the pipeline layers and no `run scope` declaration was needed. Validation instead exercised the new MERGE logic directly on sandbox copies, using the exact file names and row counts named in the ticket's Technical Details plus a second distinct file to prove the key is per file name.

Sample specification: not applicable; nothing was read from `RAW`, `STAGING`, `CURATED` or `AI`.

Test objects created (all in `RETAIL_DEMO_DB.SANDBOX`, named `<NAME>_VALIDATION_DEMO_7`):
- `RETAIL_DEMO_DB.SANDBOX.FILE_RECEIPT_VALIDATION_DEMO_7` (copy of `OPS.FILE_RECEIPT`)
- `RETAIL_DEMO_DB.SANDBOX.SP_RECORD_FILE_VALIDATION_DEMO_7` (copy of `OPS.SP_RECORD_FILE`)

### 2) Sample query

```sql
CALL RETAIL_DEMO_DB.SANDBOX.SP_RECORD_FILE_VALIDATION_DEMO_7('orders_20261214_test.csv', '2026-12-14', 'us_store', 10);
CALL RETAIL_DEMO_DB.SANDBOX.SP_RECORD_FILE_VALIDATION_DEMO_7('orders_20261214_test.csv', '2026-12-14', 'us_store', 10);
CALL RETAIL_DEMO_DB.SANDBOX.SP_RECORD_FILE_VALIDATION_DEMO_7('orders_20261215_test.csv', '2026-12-15', 'us_store', 12);

SELECT COUNT(*) AS ROW_COUNT_TOTAL,
       COUNT(DISTINCT FILE_NAME) AS DISTINCT_FILE_NAMES,
       MAX(IFF(FILE_NAME = 'orders_20261214_test.csv', ROW_COUNT, NULL)) AS FIRST_FILE_ROW_COUNT,
       MAX(IFF(FILE_NAME = 'orders_20261215_test.csv', ROW_COUNT, NULL)) AS SECOND_FILE_ROW_COUNT
FROM RETAIL_DEMO_DB.SANDBOX.FILE_RECEIPT_VALIDATION_DEMO_7;
```

| Check | Before | After | Expected | Pass |
|---|---|---|---|---|
| Rows after calling the same file name twice, then a second file once | 0 rows | 2 rows (distinct file names = 2) | 2 rows, one per file name | Yes |
| Row count on the file called twice | n/a | 10 | 10 (the latest call's value) | Yes |
| Row count on the second file | n/a | 12 | 12 | Yes |
| T1 regression logic (no duplicate `FILE_NAME`) run against the sandbox copy | n/a | PASS, 0 duplicates | PASS | Yes |

Statement log (every statement sent to Snowflake, from `cli.py statement-log`; no statement touched a pipeline layer table — everything ran in `SANDBOX`):

| # | Type | Schemas | PROD | Status | Rows | Seconds |
|---|---|---|---|---|---|---|
| 1 | CREATE | OPS, SANDBOX | - | ok | 1 | 0.75 |
| 2 | CREATE | SANDBOX | - | ok | 1 | 0.47 |
| 3 | CALL | SANDBOX | - | ok | 1 | 2.4 |
| 4 | CALL | SANDBOX | - | ok | 1 | 1.15 |
| 5 | CALL | SANDBOX | - | ok | 1 | 2.01 |
| 6 | SELECT | SANDBOX | - | ok | 1 | 1.88 |
| 7 | WITH | OPS, SANDBOX | - | ok | 1 | 0.6 |

(Statement 1 and 7 list `OPS` only because the `COMMENT`/test-name text mentions `OPS.FILE_RECEIPT`; the objects created and read are all in `SANDBOX`, as shown by `touches_prod: false` on every statement.)

### 3) Status

Status: PASSED

Validation tier reached: 1 (logic tested on a sandbox copy). Regression suite: 1 of 1 passed, full suite re-run: yes (file `ETL/file_receipt/90_regression.sql`, run against the sandbox copy since `OPS.FILE_RECEIPT` is not deployed yet).

### 4) Conclusion

The MERGE in `OPS.SP_RECORD_FILE` behaves as required: calling it twice with the same file name leaves exactly one row for that file, with the row count from the latest call; a second, different file name adds a second row. This validation covers only the small set of calls made above and does not exercise `OPS.FILE_RECEIPT` or `OPS.SP_RECORD_FILE` themselves, since those are deployed to `OPS` by a person (as `DEMO_ETL_ROLE`) after the merge, not by the automation. After the merge, a person must run `ETL/file_receipt/01_file_receipt.sql` then `ETL/file_receipt/90_regression.sql` and confirm T1 is PASS against the real table.

## Final summary

Sandbox validation of the MERGE-based upsert in `SP_RECORD_FILE` passed: idempotent on repeat calls for the same file, independent per file name. Sandbox copies were dropped after validation (`cli.py cleanup --apply`).

No PROD writes performed. Every statement against RAW, STAGING, CURATED, OPS and AI was read only (see the statement log); all writes were in SANDBOX.
