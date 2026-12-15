# Jira stories for the demo (project key `DEMO`)

Create a Jira Cloud project with key `DEMO` (Scrum or Kanban, any template). Assign the stories to yourself, add the label `agent-eligible`, and move a story to **In Progress** when you want the automation to pick it up. Paste each story as written: **every story has a Technical Details section, and the agent builds exactly the names written there.** That is what makes the build repeatable on a new trial account.

The environment (roles, warehouses, database, schemas, grants, the simulated order system) comes from `setup/00` to `setup/03`. Everything else is built from these stories. The finished reference solution is in `reference/` and is only a fallback.

Order: DEMO-1 (pipeline), then DEMO-2 (agent), then the incident, then DEMO-3 (bug). Each one is merged and deployed by a person before the next starts.

Standard story layout used below: **Description, Acceptance criteria, Technical Details, After the merge (a person does this).**

---

## DEMO-1 (Story): Build the orders data pipeline as a Snowflake task graph

**Description**

Orders from the retail order system land as one CSV file per day. Build the pipeline that loads each file once, cleans and deduplicates the orders, builds the daily sales numbers for reporting, and checks the data quality, all scheduled by a Snowflake task graph.

**Acceptance criteria**

1. A daily task graph at 06:00 UTC loads new files, cleans and merges them, rebuilds the sales table for the last 30 days, then runs the data-quality checks.
2. Running the graph twice does not load a file twice and does not double count an order.
3. A row that cannot be typed (missing order id, bad timestamp, bad number) goes to the rejected table with a reason; it is never silently dropped.
4. Every step writes one line to the run log. A failed step fails its task.
5. Failed data-quality checks are recorded and logged as a warning; they do not stop the graph.
6. `ETL/orders_pipeline/90_regression.sql` has one test per rule above, each returning PASS or FAIL.
7. A one-time script loads 14 days of history through the pipeline. The automation writes it but never runs it.
8. Validated on a sample in the SANDBOX schema; no write outside SANDBOX during validation.

**Technical Details**

*Where and who:* database `RETAIL_DEMO_DB`; deployed by a person as role `DEMO_ETL_ROLE` on warehouse `DEMO_ETL_WH`; the automation validates as `DEMO_AGENT_ROLE` (sandbox only).

*Input (already provided by the environment):* files in `@RETAIL_DEMO_DB.RAW.ORDERS_STAGE/inbound/`, named `orders_YYYYMMDD_<time>.csv`, one header row, 10 text columns in this order: `ORDER_ID, CUSTOMER_ID, ORDER_TS, COUNTRY, CATEGORY, QUANTITY, UNIT_PRICE, CURRENCY, STATUS, SOURCE_SYSTEM`. About 2% of orders arrive twice. Some country codes are lower case.

*Objects to create* (tables with `CREATE TABLE IF NOT EXISTS`, every table with a COMMENT):

| Object | Kind | Notes |
|---|---|---|
| `RAW.FF_ORDERS_LOAD` | file format | CSV, quoted fields, `SKIP_HEADER = 1` |
| `RAW.ORDERS_RAW` | table | the 10 text columns plus `SOURCE_FILE` (from `METADATA$FILENAME`) and `LOADED_AT` (default `SYSDATE()`); all text |
| `RAW.ORDERS_RAW_STREAM` | stream | on `RAW.ORDERS_RAW`, `APPEND_ONLY = TRUE` |
| `STAGING.ORDERS_CLEAN` | table | `ORDER_ID` (primary key), `CUSTOMER_ID`, `ORDER_TS` timestamp, `ORDER_DATE` date, `COUNTRY` (upper case), `CATEGORY`, `QUANTITY` number, `UNIT_PRICE` number(12,2), `AMOUNT` = quantity x unit price, `CURRENCY`, `STATUS` (upper case), `SOURCE_SYSTEM`, `SOURCE_FILE`, `LOADED_AT` |
| `STAGING.ORDERS_REJECTED` | table | `ORDER_ID`, `SOURCE_FILE`, `REASON`, `RAW_ROW` (variant), `REJECTED_AT` |
| `CURATED.DAILY_SALES` | table | grain `ORDER_DATE, COUNTRY, CATEGORY`; `ORDERS` (not cancelled), `UNITS` (not cancelled), `REVENUE` (COMPLETED and SHIPPED only), `REFRESHED_AT` |
| `OPS.RUN_LOG` | table | `RUN_ID, STEP, STATUS (OK, WARN, FAILED), ROWS_AFFECTED, MESSAGE, LOGGED_AT` |
| `OPS.DQ_RESULTS` | table | `RUN_ID, CHECK_NAME, STATUS (PASS, FAIL), OBSERVED, EXPECTED, DETAIL, CHECKED_AT` |

*Procedures* (Snowflake Scripting, `EXECUTE AS OWNER`, each logs to `OPS.RUN_LOG` and re-raises errors), all in schema `OPS`, each taking the run id as `P_RUN_ID VARCHAR`:

| Procedure | What it does |
|---|---|
| `SP_LOG(P_RUN_ID, P_STEP, P_STATUS, P_ROWS, P_MESSAGE)` | inserts one line into `OPS.RUN_LOG` |
| `SP_INGEST` | `COPY INTO RAW.ORDERS_RAW` from the stage with a transformation that adds the file name; `ON_ERROR = ABORT_STATEMENT` |
| `SP_CLEAN_MERGE` | reads the stream into a temporary table (consumes it once); rejects untypeable rows; `MERGE` into `STAGING.ORDERS_CLEAN` with a source de-duplicated by `QUALIFY ROW_NUMBER() OVER (PARTITION BY ORDER_ID ORDER BY LOADED_AT DESC, SOURCE_FILE DESC) = 1` |
| `SP_DAILY_SALES` | in one transaction: delete the last 30 days from `CURATED.DAILY_SALES`, insert the recomputed rows from `STAGING.ORDERS_CLEAN` |
| `SP_DQ_CHECK` | writes these checks to `OPS.DQ_RESULTS`: `NO_DUPLICATE_ORDER_IDS`; `RAW_TO_STAGING_RECONCILIATION` (distinct raw order ids = staged + rejected); `AVG_ORDER_AMOUNT_VS_PRIOR_7_DAYS:<SOURCE_SYSTEM>` (newest day's average amount between 0.5 and 2.0 times the previous 7 days, per source system); `CURATED_REVENUE_MATCHES_STAGING` (30 day revenue agrees within 0.01); then logs `OK` or `WARN` |

*Task graph* (schema `OPS`, warehouse `DEMO_ETL_WH`, each task passes `SYSTEM$TASK_RUNTIME_INFO('CURRENT_TASK_GRAPH_RUN_GROUP_ID')` as the run id):

`T_INGEST` (root, `USING CRON 0 6 * * * UTC`) then `T_CLEAN_MERGE` then `T_DAILY_SALES` then `T_DQ_CHECK`. Create the root suspended, resume the children first, leave the root suspended in the files (a person resumes it).

*Files to add:* `ETL/orders_pipeline/01_tables.sql`, `02_procedures.sql`, `03_tasks.sql`, `90_regression.sql`, and `Update_Scripts/DEMO-1_backfill_14_days.sql` (for each of the 14 days ending the day before yesterday: `CALL RAW.SP_SOURCE_EXPORT(<date>, 300)` then `CALL OPS.SP_INGEST('BACKFILL')`; then clean, daily sales, checks; with a read-only check that the target is empty first).

*Regression tests (`90_regression.sql`, one row per test):* T1 no duplicate order ids; T2 every raw order is staged or rejected; T3 revenue in `DAILY_SALES` equals revenue in `ORDERS_CLEAN` for 30 days; T4 no cancelled order counted in revenue; T5 country codes are all upper case; T6 `RUN_LOG` has a line for each step of the latest run; T7 average order amount is similar for every source system.

*Validation (SANDBOX only):* copy a few days of rows into `ORDERS_RAW_VALIDATION_DEMO_1`, deploy key-named copies of the procedures (`SP_CLEAN_MERGE_VALIDATION_DEMO_1` and so on) and the four tasks (created suspended, `T_*_VALIDATION_DEMO_1`), call the procedures directly, and run the regression logic against the copies. The automation cannot run `EXECUTE TASK`, so the graph itself is proven after the merge. Say so in `DEMO-1_VALIDATION.md`.

*Standards that apply:* `docs/standards.md` sections 3, 4, 6, 7, 8.

**After the merge (a person does this)**

1. As `DEMO_ETL_ROLE`, run the four ETL files in order, then the backfill script, then `90_regression.sql` (all PASS).
2. `EXECUTE TASK RETAIL_DEMO_DB.OPS.T_INGEST` once and confirm every task `SUCCEEDED` in the task history.

---

## DEMO-2 (Story): Build the Retail Operations Cortex Agent

**Description**

Business and operations people want to ask questions in plain English: how much did we sell, which data-quality checks failed, how long did the pipeline take, which files arrived. Build semantic views over the pipeline tables and a Cortex Agent that answers from them.

**Depends on:** DEMO-1 merged and deployed (the tables must exist and hold data). If they do not, the automation stops at the readiness gate and says so.

**Acceptance criteria**

1. Four semantic views exist, one per area (sales, data quality, pipeline runs, order batches).
2. One agent uses all four as tools and answers the three sample questions below correctly.
3. A business user (`DEMO_ANALYST_ROLE`) can use the agent and nothing else in the database beyond reading the curated, staging and ops tables.
4. The agent never writes data (it only has analyst text-to-SQL tools).
5. Validated in the SANDBOX schema under key-named copies before deployment.

**Technical Details**

*Where and who:* schema `RETAIL_DEMO_DB.AI`, deployed by a person as `DEMO_ADMIN`; warehouse `DEMO_AGENT_WH`; the automation validates as `DEMO_AGENT_ROLE` in `SANDBOX`.

*Semantic views* (each with a comment, synonyms for the business terms, and the listed facts, dimensions and metrics):

| View | Source table | Facts / metrics | Dimensions |
|---|---|---|---|
| `AI.SALES_SV` | `CURATED.DAILY_SALES` | `REVENUE`, `ORDERS`, `UNITS`; metrics total revenue, total orders, revenue per order | `ORDER_DATE`, `COUNTRY`, `CATEGORY` |
| `AI.DQ_RESULTS_SV` | `OPS.DQ_RESULTS` | metric failed check count | `RUN_ID`, `CHECK_NAME`, `STATUS`, `CHECKED_AT`, `DETAIL` |
| `AI.RUN_LOG_SV` | `OPS.RUN_LOG` | `ROWS_AFFECTED`; metric rows processed | `RUN_ID`, `STEP`, `STATUS`, `MESSAGE`, `LOGGED_AT` |
| `AI.ORDER_BATCHES_SV` | `STAGING.ORDERS_CLEAN` | metric orders per file, average order amount | `SOURCE_FILE`, `SOURCE_SYSTEM`, `COUNTRY`, `CURRENCY`, `LOADED_AT` |

*Agent:* `AI.RETAIL_OPS_AGENT`, `CREATE AGENT ... FROM SPECIFICATION`, orchestration auto, response instruction "Be brief. Give numbers with units. Always say which table the answer came from." Four tools of type `cortex_analyst_text_to_sql`, names `SalesAnalyst`, `DataQualityAnalyst`, `PipelineRunAnalyst`, `OrderBatchAnalyst`, each pointing at the view above, all using warehouse `DEMO_AGENT_WH`.

*Grants:* `SELECT` on each semantic view and `USAGE` on the agent to `DEMO_ANALYST_ROLE`. Database roles `SNOWFLAKE.CORTEX_USER`, `CORTEX_AGENT_USER`, `CORTEX_ANALYST_USER` are already granted by the setup.

*Files to add:* `AI/01_semantic_views.sql`, `AI/02_agent.sql`, `AI/03_grants.sql`, `AI/90_agent_questions.md` (the three questions and the expected kind of answer).

*Sample questions the agent must answer:* (1) "What was revenue by country last week?" (2) "Which data quality checks failed recently?" (3) "How long did the last pipeline run take, step by step?"

*Validation (SANDBOX only):* create `SALES_SV_VALIDATION_DEMO_2` (and the other three with the same suffix) over the real tables, and `RETAIL_OPS_AGENT_VALIDATION_DEMO_2` pointing at them; check each view with a `SELECT ... FROM SEMANTIC_VIEW(...)` query; ask the three questions; record the kind of each answer (counts and aggregates, never rows) in `DEMO-2_VALIDATION.md`. Clean up with `cleanup`.

*Standards that apply:* `docs/standards.md` sections 2, 4, 5. The automation never writes to the `AI` schema itself.

**After the merge (a person does this)**

1. As `DEMO_ADMIN`, run the three AI files in order.
2. As `DEMO_ANALYST_ROLE`, ask the three questions in Snowsight (Cortex Agents).

---

## DEMO-3 (Bug): Germany revenue jumped 100 times yesterday

**Description**

The finance dashboard shows revenue for Germany (and also France and Great Britain) about 100 times higher than normal for yesterday. All pipeline tasks show SUCCEEDED, so nothing alerted. Find the root cause, fix the pipeline so it cannot happen again, and prepare the repair of the bad data.

**Acceptance criteria**

1. **The root-cause analysis is read only.** No data is changed and no table is altered while finding the cause (queries and metadata only; not even a sandbox copy). `DEMO-3_ROOT_CAUSE.md` names the source system, the file and the exact change in the data, with counts.
2. The clean step converts amounts sent in cents (currency `USD_CENTS`) to dollars and stores the currency as `USD`.
3. A currency code the pipeline does not know goes to `STAGING.ORDERS_REJECTED` with the reason `UNKNOWN_CURRENCY` and is not loaded.
4. A one-time script repairs the rows already loaded: dry-run query first, backup table, then the update, then a check. The automation writes it but never runs it.
5. A new regression test fails on the old logic and passes on the new logic.
6. Validated on a sample in the SANDBOX schema.

**Technical Details**

*Start the run read only:* `run init --key DEMO-3 --title "..." --read-only`; declare the tables to query with `run scope`: `RETAIL_DEMO_DB.STAGING.ORDERS_CLEAN`, `RETAIL_DEMO_DB.STAGING.ORDERS_REJECTED`, `RETAIL_DEMO_DB.RAW.ORDERS_RAW`, `RETAIL_DEMO_DB.CURATED.DAILY_SALES`, `RETAIL_DEMO_DB.OPS.DQ_RESULTS`, `RETAIL_DEMO_DB.OPS.RUN_LOG`.

*Where to look (hints, not the answer):* `OPS.DQ_RESULTS` has a failed check for the newest run; compare the average order amount and the currency per `SOURCE_SYSTEM` and `SOURCE_FILE` for the last 3 days in `STAGING.ORDERS_CLEAN` and `RAW.ORDERS_RAW`; compare `CURATED.DAILY_SALES` revenue per country per day. Use `OPS.RUN_LOG` for which file each run loaded.

*Fix (after the cause is documented and the run is switched to sandbox-write with a reason):* change `OPS.SP_CLEAN_MERGE` in `ETL/orders_pipeline/02_procedures.sql`: `UNIT_PRICE` divided by 100 and `CURRENCY` set to `USD` when the source sends `USD_CENTS`; any currency other than `USD` and `USD_CENTS` is rejected with the reason `UNKNOWN_CURRENCY`. No other behaviour changes.

*Repair script:* `Update_Scripts/DEMO-3_repair_usd_cents.sql`, run by a person as `DEMO_ETL_ROLE` after the merge and deploy. Steps: (1) read-only count of `STAGING.ORDERS_CLEAN` rows with `CURRENCY = 'USD_CENTS'`; (2) `CREATE TABLE STAGING.ORDERS_CLEAN_BKP_DEMO_3 AS SELECT` those rows; (3) `UPDATE` them: `UNIT_PRICE = UNIT_PRICE / 100`, `AMOUNT = QUANTITY * UNIT_PRICE / 100`, `CURRENCY = 'USD'`; (4) `CALL OPS.SP_DAILY_SALES('REPAIR_DEMO_3')`; (5) read-only check that no `USD_CENTS` row remains and the average amount per source system is back within the normal range.

*Regression tests to add to `90_regression.sql`:* T8 no staged order has a currency other than `USD`; T9 no source system's newest-day average amount is more than 2 times its prior 7 days.

*Validation (SANDBOX only):* copy the affected rows (the bad file's orders plus a baseline sample) into `ORDERS_RAW_VALIDATION_DEMO_3`; deploy the changed procedure as `SP_CLEAN_MERGE_VALIDATION_DEMO_3`; compare per order and in total before and after; check that rows with an unknown currency are rejected. Counts only in the documents.

*Standards that apply:* `docs/standards.md` sections 3, 8, 9, 10. A bug also needs `DEMO-3_ROOT_CAUSE.md`.

**After the merge (a person does this)**

1. As `DEMO_ETL_ROLE`, deploy the changed `02_procedures.sql`.
2. Run the repair script; run `90_regression.sql`; confirm the revenue for Germany is normal again.

---

## Optional extra stories (rehearsal)

- **DEMO-4 (Story, small change):** add a customer-level daily summary `CURATED.CUSTOMER_DAILY` (`ORDER_DATE`, `CUSTOMER_ID`, `ORDERS`, `UNITS`, `REVENUE`, `FIRST_ORDER_DATE`, `IS_REPEAT`), a procedure `OPS.SP_CUSTOMER_DAILY`, and a task `T_CUSTOMER_DAILY` after `T_CLEAN_MERGE`. Good for a short live run because it is a small change on top of the finished pipeline. Justification (standards section 5): `DAILY_SALES` has no customer dimension and distinct customers cannot be derived from it.
- **DEMO-5 (Story, no acceptance criteria on purpose):** "Add net revenue to daily sales". The automation should stop at the readiness gate and ask the question. Shows the gate.
