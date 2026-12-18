# Knowledge: DEMO-7 Record each source file that lands

Purpose: what a person needs to know about this change in six months, without reading the ticket.

## What changed

- Objects and files: `ETL/file_receipt/01_file_receipt.sql` (new table `RETAIL_DEMO_DB.OPS.FILE_RECEIPT`, new procedure `RETAIL_DEMO_DB.OPS.SP_RECORD_FILE`), `ETL/file_receipt/90_regression.sql` (new regression file, test T1).

## Why

Nothing recorded which source files had landed, so there was no way to tell whether a file had already been processed or to see a file's row count at a glance.

## Design decisions

| Decision | Alternatives considered | Why this one |
|---|---|---|
| `OPS.SP_RECORD_FILE` uses a single `MERGE` keyed on `FILE_NAME` | Separate `INSERT` then `UPDATE` with an existence check | `MERGE` is one statement, matches the existing `SP_CLEAN_MERGE` pattern in `reference/orders_pipeline/02_procedures.sql`, and is naturally safe to call twice |
| New file `ETL/file_receipt/01_file_receipt.sql` rather than adding to `ETL/orders_pipeline/01_tables.sql` | Add the table/procedure to the existing orders pipeline files | The ticket names a new pipeline folder (`file_receipt`) and file names in Technical Details; file receipts are not specific to the orders pipeline |

## New table, column or step (standards section 5)

- Existing object checked: `RAW.SOURCE_SIMULATOR_CONFIG`
- Cost driver: one row added per landed file, one file per day — negligible row growth and no added warehouse time beyond the MERGE itself
- Why it could not be derived from an existing object: `RAW.SOURCE_SIMULATOR_CONFIG` stores one setting (`EU_POS_SENDS_CENTS`), not one row per file; a file name cannot be derived from it

## Gotchas and behaviour to know

- `OPS.FILE_RECEIPT` and `OPS.SP_RECORD_FILE` are not deployed to `OPS` by this PR. As stated in the ticket's "After the merge" section, a person deploys them by running `ETL/file_receipt/01_file_receipt.sql` as `DEMO_ETL_ROLE`, then runs `ETL/file_receipt/90_regression.sql` and confirms T1 is PASS.
- Calling `SP_RECORD_FILE` again for the same file name overwrites `BATCH_DATE`, `SOURCE_SYSTEM`, `ROW_COUNT` and `RECORDED_AT` with the latest call's values; it does not keep history of earlier calls for that file.

## Assumptions to confirm in review

- `SOURCE_SYSTEM` and `BATCH_DATE` are expected to come from the same call that reports `ROW_COUNT` for a file (no partial updates across calls).

## Defect?

Not a defect, no root cause analysis.

## Review feedback (added after the PR is reviewed)

- (none yet)
