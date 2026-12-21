# Knowledge: DEMO-8 Add a country list for reports

Purpose: what a person needs to know about this change in six months, without reading the ticket.

## What changed

- Objects and files: `ETL/country/01_country.sql` (new table `RETAIL_DEMO_DB.CURATED.COUNTRY`, loaded with 5 rows), `ETL/country/90_regression.sql` (new regression file, test T1).

## Why

Reports show a 2-letter country code with no name; `CURATED.COUNTRY` lets a report join the code to a readable name (e.g. "DE" to "Germany").

## Design decisions

| Decision | Alternatives considered | Why this one |
|---|---|---|
| Load the 5 rows with a `MERGE` rather than a plain `INSERT` | Plain `INSERT` guarded by a row-count check | `MERGE` is naturally safe to run twice (standards section 6: "a step is safe to run twice and gives the same result"), matching the `01_*.sql` file being re-run without creating duplicates |
| New file `ETL/country/01_country.sql` rather than adding to an existing pipeline's table file | Add to `ETL/orders_pipeline/01_tables.sql` | The ticket names a new pipeline folder (`country`) and file names in Technical Details; the country list is not specific to the orders pipeline |

## New table, column or step (standards section 5)

- Existing object checked: none stores a country name (checked `ORDERS`/`DAILY_SALES`, which only carry the 2-letter code)
- Cost driver: five rows, loaded once, never refreshed — negligible
- Why it could not be derived from an existing object: the code alone cannot produce "Germany"; no existing table or column holds country names

## Gotchas and behaviour to know

- `CURATED.COUNTRY` is not deployed by this PR. As stated in the ticket's "After the merge" section, a person deploys it by running `ETL/country/01_country.sql` as `DEMO_ETL_ROLE`, then runs `ETL/country/90_regression.sql` and confirms T1 is PASS.
- The table is not refreshed after the initial load; a sixth country would need a follow-up change to `01_country.sql`.
- No join from `ORDERS`/`DAILY_SALES`/the AI semantic views to `CURATED.COUNTRY` exists yet; this ticket only adds the lookup table, not the join.

## Assumptions to confirm in review

- Only the five codes in the ticket (US, CA, DE, FR, GB) are in scope; no other country appears in the pipeline today.

## Defect?

Not a defect, no root cause analysis.

## Review feedback (added after the PR is reviewed)

- (none yet)
