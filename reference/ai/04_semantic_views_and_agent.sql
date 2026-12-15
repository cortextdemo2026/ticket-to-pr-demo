-- 04  Semantic views and the Cortex Agent. Run as DEMO_ADMIN after the baseline (03).
-- The agent answers business questions (revenue) and operations questions (why did a check fail?).
-- It has four tools, one per semantic view, and runs its SQL on DEMO_AGENT_WH.

USE ROLE DEMO_ADMIN;
USE WAREHOUSE DEMO_AGENT_WH;
USE DATABASE RETAIL_DEMO_DB;

-- ---------------------------------------------------------------- semantic views
CREATE OR REPLACE SEMANTIC VIEW RETAIL_DEMO_DB.AI.SALES_SV
  TABLES (
    daily_sales AS RETAIL_DEMO_DB.CURATED.DAILY_SALES
      PRIMARY KEY (ORDER_DATE, COUNTRY, CATEGORY)
      COMMENT = 'Daily revenue by country and product category'
  )
  DIMENSIONS (
    daily_sales.order_date AS ORDER_DATE WITH SYNONYMS = ('date', 'day') COMMENT = 'Calendar day of the order',
    daily_sales.country    AS COUNTRY    WITH SYNONYMS = ('market', 'region') COMMENT = 'Two letter country code: US, CA, DE, FR, GB',
    daily_sales.category   AS CATEGORY   WITH SYNONYMS = ('product category', 'department') COMMENT = 'Product category'
  )
  METRICS (
    daily_sales.total_revenue AS SUM(daily_sales.REVENUE) WITH SYNONYMS = ('sales', 'revenue') COMMENT = 'Revenue in USD from completed and shipped orders',
    daily_sales.total_orders  AS SUM(daily_sales.ORDERS)  WITH SYNONYMS = ('order count') COMMENT = 'Orders that were not cancelled',
    daily_sales.total_units   AS SUM(daily_sales.UNITS)   COMMENT = 'Units sold in non-cancelled orders'
  )
  COMMENT = 'Business view of daily sales';

CREATE OR REPLACE SEMANTIC VIEW RETAIL_DEMO_DB.AI.DQ_RESULTS_SV
  TABLES (
    dq AS RETAIL_DEMO_DB.OPS.DQ_RESULTS
      COMMENT = 'One row per data-quality check per pipeline run'
  )
  DIMENSIONS (
    dq.run_id     AS RUN_ID     COMMENT = 'Pipeline run identifier. BASELINE for the initial load, a number for each task graph run',
    dq.check_name AS CHECK_NAME COMMENT = 'Name of the check; for amount checks the source system is after the colon',
    dq.status     AS STATUS     COMMENT = 'PASS or FAIL',
    dq.observed   AS OBSERVED   COMMENT = 'Value the check measured',
    dq.expected   AS EXPECTED   COMMENT = 'Value or range the check expected',
    dq.detail     AS DETAIL     COMMENT = 'Human readable explanation',
    dq.checked_at AS CHECKED_AT COMMENT = 'When the check ran (UTC)'
  )
  METRICS (
    dq.check_count AS COUNT(dq.CHECK_NAME) COMMENT = 'Number of checks. Filter status = FAIL to count failures'
  )
  COMMENT = 'Data-quality check results';

CREATE OR REPLACE SEMANTIC VIEW RETAIL_DEMO_DB.AI.RUN_LOG_SV
  TABLES (
    run_log AS RETAIL_DEMO_DB.OPS.RUN_LOG
      COMMENT = 'One row per pipeline step per run'
  )
  DIMENSIONS (
    run_log.run_id    AS RUN_ID    COMMENT = 'Pipeline run identifier',
    run_log.step      AS STEP      COMMENT = 'SOURCE_EXPORT, INGEST, CLEAN_MERGE, DAILY_SALES or DQ_CHECK',
    run_log.status    AS STATUS    COMMENT = 'OK, WARN or FAILED',
    run_log.message   AS MESSAGE   COMMENT = 'Details: file name, row counts or error text',
    run_log.logged_at AS LOGGED_AT COMMENT = 'When the step finished (UTC)'
  )
  METRICS (
    run_log.rows_total AS SUM(run_log.ROWS_AFFECTED) COMMENT = 'Rows processed by the step',
    run_log.step_count AS COUNT(run_log.STEP)        COMMENT = 'Number of step executions'
  )
  COMMENT = 'Pipeline step history';

CREATE OR REPLACE SEMANTIC VIEW RETAIL_DEMO_DB.AI.ORDER_BATCHES_SV
  TABLES (
    orders AS RETAIL_DEMO_DB.STAGING.ORDERS_CLEAN
      PRIMARY KEY (ORDER_ID)
      COMMENT = 'One row per cleaned order, with the source system and the file it arrived in'
  )
  DIMENSIONS (
    orders.order_date    AS ORDER_DATE    COMMENT = 'Calendar day of the order',
    orders.country       AS COUNTRY       COMMENT = 'Two letter country code',
    orders.source_system AS SOURCE_SYSTEM COMMENT = 'WEB, POS_US or POS_EU',
    orders.source_file   AS SOURCE_FILE   COMMENT = 'File the order arrived in',
    orders.currency      AS CURRENCY      COMMENT = 'Currency code exactly as the source sent it',
    orders.status        AS STATUS        COMMENT = 'COMPLETED, SHIPPED, CANCELLED or RETURNED',
    orders.loaded_at     AS LOADED_AT     COMMENT = 'When the file was loaded (UTC)'
  )
  METRICS (
    orders.order_count      AS COUNT(orders.ORDER_ID)  COMMENT = 'Number of orders',
    orders.avg_unit_price   AS AVG(orders.UNIT_PRICE)  COMMENT = 'Average unit price',
    orders.avg_order_amount AS AVG(orders.AMOUNT)      COMMENT = 'Average order amount',
    orders.total_amount     AS SUM(orders.AMOUNT)      COMMENT = 'Sum of order amounts'
  )
  COMMENT = 'Order level view for tracing numbers back to source systems and files';

-- ---------------------------------------------------------------- agent
CREATE OR REPLACE AGENT RETAIL_DEMO_DB.AI.RETAIL_OPS_AGENT
  COMMENT = 'Answers sales questions and explains data-quality failures for the orders pipeline'
  FROM SPECIFICATION
  $$
  models:
    orchestration: auto

  instructions:
    response: "Answer briefly. Show numbers with their unit (USD, orders). When you explain a data problem, name the source system, the file and the date, and say what you checked."
    orchestration: "For sales questions use SalesAnalyst. For 'is the data healthy', 'why did a check fail' or 'what went wrong' questions: start with DataQualityAnalyst, then PipelineRunAnalyst for the run that failed, then OrderBatchAnalyst to compare source systems and files. Never guess a cause that the data does not show."

  tools:
    - tool_spec:
        type: "cortex_analyst_text_to_sql"
        name: "SalesAnalyst"
        description: "Revenue, orders and units by day, country and category"
    - tool_spec:
        type: "cortex_analyst_text_to_sql"
        name: "DataQualityAnalyst"
        description: "Results of the data-quality checks per pipeline run: which checks failed, observed and expected values"
    - tool_spec:
        type: "cortex_analyst_text_to_sql"
        name: "PipelineRunAnalyst"
        description: "Step by step log of each pipeline run: rows processed, file names, warnings and errors"
    - tool_spec:
        type: "cortex_analyst_text_to_sql"
        name: "OrderBatchAnalyst"
        description: "Order level statistics by source system, file, currency and day, used to find where bad numbers come from"

  tool_resources:
    SalesAnalyst:
      semantic_view: "RETAIL_DEMO_DB.AI.SALES_SV"
      execution_environment:
        type: "warehouse"
        warehouse: "DEMO_AGENT_WH"
        query_timeout: 60
    DataQualityAnalyst:
      semantic_view: "RETAIL_DEMO_DB.AI.DQ_RESULTS_SV"
      execution_environment:
        type: "warehouse"
        warehouse: "DEMO_AGENT_WH"
        query_timeout: 60
    PipelineRunAnalyst:
      semantic_view: "RETAIL_DEMO_DB.AI.RUN_LOG_SV"
      execution_environment:
        type: "warehouse"
        warehouse: "DEMO_AGENT_WH"
        query_timeout: 60
    OrderBatchAnalyst:
      semantic_view: "RETAIL_DEMO_DB.AI.ORDER_BATCHES_SV"
      execution_environment:
        type: "warehouse"
        warehouse: "DEMO_AGENT_WH"
        query_timeout: 60
  $$;

-- ---------------------------------------------------------------- who may use it
GRANT SELECT ON SEMANTIC VIEW RETAIL_DEMO_DB.AI.SALES_SV         TO ROLE DEMO_ANALYST_ROLE;
GRANT SELECT ON SEMANTIC VIEW RETAIL_DEMO_DB.AI.DQ_RESULTS_SV    TO ROLE DEMO_ANALYST_ROLE;
GRANT SELECT ON SEMANTIC VIEW RETAIL_DEMO_DB.AI.RUN_LOG_SV       TO ROLE DEMO_ANALYST_ROLE;
GRANT SELECT ON SEMANTIC VIEW RETAIL_DEMO_DB.AI.ORDER_BATCHES_SV TO ROLE DEMO_ANALYST_ROLE;
GRANT USAGE ON AGENT RETAIL_DEMO_DB.AI.RETAIL_OPS_AGENT TO ROLE DEMO_ANALYST_ROLE;

SHOW AGENTS IN SCHEMA RETAIL_DEMO_DB.AI;
SHOW SEMANTIC VIEWS IN SCHEMA RETAIL_DEMO_DB.AI;

-- Try it in Snowsight: AI & ML > Agents > RETAIL_OPS_AGENT, as DEMO_ANALYST_ROLE. First questions:
--   What was revenue by country yesterday and the day before?
--   Did any data-quality check fail in the latest run?
