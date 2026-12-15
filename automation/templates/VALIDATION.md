Title: {{KEY}} {{TITLE}}
Date: {{DATE}}
User: {{USER}}

Run id: {{RUN_ID}} | Branch: {{BRANCH}} | Role: DEMO_AGENT_ROLE | Warehouse: DEMO_AGENT_WH

## Problem statement

{{PROBLEM_STATEMENT}}

## Goal

{{GOAL}}

## Validation details

Repeat the four parts below for each validation case. Counts and aggregates only: no raw rows.

### 1) Validation analysis (notes)

What was checked and why, how the sample was chosen (named cases from the ticket, edge cases, baseline), and what was compared (before and after, per key and as aggregates).

{{ANALYSIS_NOTES}}

Sample specification (what was copied from the pipeline layers; read only):

| Source table | Rows in table | Date window | Row cap | Rows copied to the sandbox |
|---|---|---|---|---|
| {{TABLE}} | {{TABLE_ROWS}} | {{WINDOW}} | {{CAP}} | {{COPIED}} |

Test objects created (all in SANDBOX, named `<NAME>_VALIDATION_<KEY>`): {{TEST_OBJECTS}}

### 2) Sample query

The query or queries that prove the change, and the aggregate result of each.

```sql
{{SAMPLE_QUERY}}
```

| Check | Before | After | Expected | Pass |
|---|---|---|---|---|
| {{CHECK}} | {{BEFORE}} | {{AFTER}} | {{EXPECTED}} | {{PASS}} |

Statement log (every statement sent to Snowflake, from `cli.py statement-log`; statements on the pipeline layers are SELECT, SHOW, DESC, GET_DDL or CLONE sources only):

| # | Type | Schemas | PROD | Status | Rows | Seconds |
|---|---|---|---|---|---|---|
| {{SEQ}} | {{TYPE}} | {{SCHEMA}} | {{PROD}} | {{RESULT_1}} | {{ROWS}} | {{SECONDS}} |

### 3) Status

Status: {{STATUS}}

Use exactly one of PASSED, FAILED or NOT RUN. Validation tier reached: {{TIER}} (1 = logic tested on a sandbox copy, 2 = plus read-only comparison with the pipeline layers, 3 = not run). Regression suite: {{CASES_PASSED}} of {{CASES_TOTAL}} passed, full suite re-run: {{FULL_RERUN}} (file `ETL/orders_pipeline/90_regression.sql`).

### 4) Conclusion

What the result means, what this validation does not cover (sample size and window, full-volume behaviour, differences between the sample and the full data: {{DIFFERENCES}}), and what a person must still do after the merge (deploy the changed objects, run the repair).

{{CONCLUSION}}

## Final summary

{{FINAL_SUMMARY}}

No PROD writes performed. Every statement against RAW, STAGING, CURATED, OPS and AI was read only (see the statement log).
