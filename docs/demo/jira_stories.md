# Jira stories for the demo (project key `DEMO`)

Create a Jira Cloud project with key `DEMO` (Scrum or Kanban, any template). Add the three labels below to the stories, assign them to yourself, and move each to **In Progress** when you want the automation to pick it up. Paste the text exactly; the descriptions are written so the readiness gate can pass (or stop, for DEMO-2).

Labels: `agent-eligible` on all three. The automation adds `agent-in-progress` and `agent-pr-opened` itself.

---

## DEMO-1 (Story): Customer-level daily summary, scheduled by the task graph

**Description**

Marketing wants to see repeat customers per day. `CURATED.DAILY_SALES` is grouped by date, country and category, so it has no customer dimension and cannot answer this. (Checked: `ORDERS_CLEAN` has `CUSTOMER_ID`, `DAILY_SALES` does not; the question needs distinct customers, which cannot be derived from the aggregate.) The cost is small: one pass over the 30-day window of `ORDERS_CLEAN` per daily run on the XSMALL pipeline warehouse.

Add a daily customer summary to the orders pipeline and let the task graph run it.

**Acceptance criteria**

1. New table `RETAIL_DEMO_DB.CURATED.CUSTOMER_DAILY` with one row per `ORDER_DATE` and `CUSTOMER_ID` for COMPLETED and SHIPPED orders: `ORDERS`, `UNITS`, `REVENUE`, `FIRST_ORDER_DATE` (the customer's first order date in the table), `IS_REPEAT` (true when the customer has an earlier order date). Table has a comment.
2. New procedure `RETAIL_DEMO_DB.OPS.SP_CUSTOMER_DAILY(run_id)` that rebuilds the rolling 30-day window inside one transaction and writes a line to `OPS.RUN_LOG`, like `SP_DAILY_SALES`.
3. New task `T_CUSTOMER_DAILY` that runs after `T_CLEAN_MERGE`, in the same graph, and does not delay `T_DAILY_SALES`.
4. A new data-quality check in `SP_DQ_CHECK`: `CUSTOMER_DAILY_REVENUE_MATCHES_DAILY_SALES` (revenue per day in both tables agrees within 0.01).
5. A new test in `ETL/orders_pipeline/90_regression.sql`; all earlier tests unchanged.
6. Validated on a sample in the SANDBOX schema; no write outside SANDBOX during validation.

---

## DEMO-2 (Story): Add a customer tool to the Cortex Agent

**Description**

Add a `CustomerAnalyst` tool to `RETAIL_DEMO_DB.AI.RETAIL_OPS_AGENT`, backed by a new semantic view over `CURATED.CUSTOMER_DAILY`, so people can ask "how many repeat customers did we have last week?"

**Acceptance criteria**

1. New semantic view `AI.CUSTOMER_SV`.
2. `RETAIL_OPS_AGENT` gets a fourth tool using it.
3. Analyst role can use the agent for the new questions.

*Expected outcome in the demo: the automation stops at the readiness gate.* The change is to the `AI` schema, which is outside what the automation may touch, and `CUSTOMER_DAILY` may not exist yet. It posts one comment with the reason and the question, opens no PR. This shows the gate and that a human stays in charge. (The agent itself is built by `setup/04_semantic_views_and_agent.sql`, which an administrator runs.)

---

## DEMO-3 (Bug): Germany revenue jumped 100x yesterday

**Description**

The finance dashboard shows revenue for Germany (and France, Great Britain) about 100 times higher than normal for yesterday. All pipeline tasks show SUCCEEDED. The data-quality table has a failed check. Find the root cause, fix the pipeline so it cannot happen again, and repair the bad data.

**Acceptance criteria**

1. The root-cause analysis is **read only**: no data is changed and no table is altered while finding the cause (queries and metadata only; not even a sandbox copy). `DEMO-3_ROOT_CAUSE.md` names the source system, the file and the exact change in the data, with counts.
2. The clean step converts amounts sent in cents (currency `USD_CENTS`) to dollars and stores the currency as `USD`.
3. A currency code the pipeline does not know goes to `STAGING.ORDERS_REJECTED` with the reason `UNKNOWN_CURRENCY` and is not loaded.
4. A one-time script `Update_Scripts/DEMO-3_repair_usd_cents.sql` fixes the rows already loaded: dry-run query first, backup table, then the update, then a check; it is **not** run by the automation.
5. A new regression test fails on the old logic and passes on the new logic.
6. Validated on a sample in the SANDBOX schema.

---

## Optional extra stories (for rehearsal, if you have time)

- **DEMO-4 (Story):** Add a `NET_REVENUE` column to `CURATED.DAILY_SALES` (revenue minus returned orders). Shows the "new column needs a reason" gate; the ticket has no acceptance criteria on purpose, so the automation stops and asks.
- **DEMO-5 (Task):** Rename a column in `STAGING.ORDERS_CLEAN`. Shows impact analysis: every procedure that names the column is listed.
