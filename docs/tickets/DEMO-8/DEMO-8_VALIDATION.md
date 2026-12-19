Title: DEMO-8 Add a country list for reports
Date: 2026-12-19
User: ticket automation (Cortex Code)

Run id: r-e2b36630 | Branch: demo/DEMO-8-add-a-country-list-for-reports | Role: DEMO_AGENT_ROLE | Warehouse: DEMO_AGENT_WH

## Problem statement

Reports show a 2-letter country code (e.g. "DE") with no name, so a report cannot show "Germany" instead.

## Goal

Add `CURATED.COUNTRY`, a five-row, unrefreshed lookup table giving each of the five known codes (US, CA, DE, FR, GB) its name.

## Validation details

### 1) Validation analysis (notes)

No pipeline table (`RAW`, `STAGING`, `CURATED`, `AI`) is read by the new table, so no sample was copied from the pipeline layers and no `run scope` declaration was needed. Validation loaded the exact five rows named in the ticket's Technical Details into a sandbox copy and checked the row count, case and blank-name invariants named in the acceptance criteria.

Sample specification: not applicable; nothing was read from `RAW`, `STAGING`, `CURATED` or `AI`.

Test objects created (in `RETAIL_DEMO_DB.SANDBOX`, named `<NAME>_VALIDATION_DEMO_8`):
- `RETAIL_DEMO_DB.SANDBOX.COUNTRY_VALIDATION_DEMO_8` (copy of `CURATED.COUNTRY`)

### 2) Sample query

```sql
MERGE INTO RETAIL_DEMO_DB.SANDBOX.COUNTRY_VALIDATION_DEMO_8 t
USING (
  SELECT 'US' AS COUNTRY_CODE, 'United States' AS COUNTRY_NAME UNION ALL
  SELECT 'CA', 'Canada' UNION ALL
  SELECT 'DE', 'Germany' UNION ALL
  SELECT 'FR', 'France' UNION ALL
  SELECT 'GB', 'United Kingdom'
) s
ON t.COUNTRY_CODE = s.COUNTRY_CODE
WHEN MATCHED THEN UPDATE SET t.COUNTRY_NAME = s.COUNTRY_NAME
WHEN NOT MATCHED THEN INSERT (COUNTRY_CODE, COUNTRY_NAME) VALUES (s.COUNTRY_CODE, s.COUNTRY_NAME);

SELECT COUNT(*) AS ROW_COUNT_TOTAL,
       COUNT_IF(COUNTRY_CODE <> UPPER(COUNTRY_CODE)) AS NOT_UPPER_CASE_COUNT,
       COUNT_IF(COUNTRY_NAME IS NULL OR TRIM(COUNTRY_NAME) = '') AS BLANK_NAME_COUNT,
       COUNT(DISTINCT COUNTRY_CODE) AS DISTINCT_CODES
FROM RETAIL_DEMO_DB.SANDBOX.COUNTRY_VALIDATION_DEMO_8;
```

| Check | Before | After | Expected | Pass |
|---|---|---|---|---|
| Row count | 0 | 5 | 5 | Yes |
| Codes not upper case | n/a | 0 | 0 | Yes |
| Blank or null names | n/a | 0 | 0 | Yes |
| Distinct codes (no duplicates) | n/a | 5 | 5 | Yes |
| T1 regression logic run against the sandbox copy | n/a | PASS | PASS | Yes |

Statement log (every statement sent to Snowflake, from `cli.py statement-log`; no statement touched a pipeline layer table — everything ran in `SANDBOX`):

| # | Type | Schemas | PROD | Status | Rows | Seconds |
|---|---|---|---|---|---|---|
| 1 | CREATE | CURATED, SANDBOX | - | ok | 1 | 0.78 |
| 2 | MERGE | SANDBOX | - | ok | 5 | 1.89 |
| 3 | SELECT | SANDBOX | - | ok | 1 | 0.68 |
| 4 | WITH | SANDBOX | - | ok | 1 | 0.71 |

(Statement 1 lists `CURATED` only because the `COMMENT` text mentions `CURATED.COUNTRY`; the object created is `SANDBOX.COUNTRY_VALIDATION_DEMO_8`, as shown by `touches_prod: false`.)

### 3) Status

Status: PASSED

Validation tier reached: 1 (logic tested on a sandbox copy). Regression suite: 1 of 1 passed, full suite re-run: yes (file `ETL/country/90_regression.sql`, run against the sandbox copy since `CURATED.COUNTRY` is not deployed yet).

### 4) Conclusion

Loading the five named rows into the sandbox copy produces exactly 5 rows, all upper-case codes, no blank or null names, and 5 distinct codes — matching the acceptance criteria. This validation covers only the five rows named in the ticket; `CURATED.COUNTRY` itself is deployed to `CURATED` by a person (as `DEMO_ETL_ROLE`) after the merge, not by the automation. After the merge, a person must run `ETL/country/01_country.sql` then `ETL/country/90_regression.sql` and confirm T1 is PASS against the real table.

## Final summary

Sandbox validation of the five-row country load passed on every invariant in the acceptance criteria. The sandbox copy was dropped after validation (`cli.py cleanup --apply`).

No PROD writes performed. Every statement against RAW, STAGING, CURATED, OPS and AI was read only (see the statement log); all writes were in SANDBOX.
