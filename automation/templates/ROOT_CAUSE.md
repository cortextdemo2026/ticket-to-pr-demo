Title: {{KEY}} {{TITLE}}
Date: {{DATE}}
User: {{USER}}

Only for bug or defect tickets. Counts and aggregates only: no raw rows.

## Problem Details

What was seen, where and since when: {{SYMPTOM}}

- Objects and consumers affected: {{IMPACT}}
- Size of the problem (counts, not rows): {{SIZE}}

## ROOT_CAUSE Details

The actual cause, down to the object, statement or condition that produces it, and why it produces the symptom.

{{ROOT_CAUSE}}

## Debugging Details

This analysis ran in a read-only run: queries and metadata only, no data or table was changed. The statement log (`cli.py statement-log`) is the evidence.

How the cause was found and confirmed: the steps taken, what was ruled out, and the evidence.

- Query or check: {{EVIDENCE_QUERY}}
- Result: {{EVIDENCE_RESULT}}
- Ruled out: {{RULED_OUT}}

## Conclusion

- Fix: {{FIX}}
- Why it was not caught earlier: {{WHY_MISSED}}
- Regression case appended: {{REGRESSION_CASE}} in `ETL/orders_pipeline/90_regression.sql`
- Standard or check to add, if any: {{STANDARD_UPDATE}}
- Data repair needed: {{REPAIR}} (if yes: a separate script in `Update_Scripts/`, dry run first, run by a person after the merge)
