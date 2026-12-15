-- ETL/orders_pipeline/90_regression.sql
-- Regression harness: one query, one row per invariant, PASS or FAIL. Read only. Run as DEMO_ETL_ROLE
-- (or DEMO_AGENT_ROLE, which can read every table used here). Run it before and after any change to the pipeline.

USE ROLE DEMO_ETL_ROLE;
USE WAREHOUSE DEMO_ETL_WH;
USE DATABASE RETAIL_DEMO_DB;

WITH latest_run AS (
  SELECT RUN_ID FROM RETAIL_DEMO_DB.OPS.DQ_RESULTS QUALIFY ROW_NUMBER() OVER (ORDER BY CHECKED_AT DESC) = 1
),
tests AS (
  SELECT 'T1 staging has one row per order' AS TEST_NAME,
         IFF(COUNT(*) = COUNT(DISTINCT ORDER_ID), 'PASS', 'FAIL') AS RESULT,
         (COUNT(*) - COUNT(DISTINCT ORDER_ID))::VARCHAR AS DETAIL
  FROM RETAIL_DEMO_DB.STAGING.ORDERS_CLEAN
  UNION ALL
  SELECT 'T2 no negative or zero amounts',
         IFF(COUNT_IF(AMOUNT <= 0) = 0, 'PASS', 'FAIL'), COUNT_IF(AMOUNT <= 0)::VARCHAR
  FROM RETAIL_DEMO_DB.STAGING.ORDERS_CLEAN
  UNION ALL
  SELECT 'T3 every country code is upper case and known',
         IFF(COUNT_IF(COUNTRY NOT IN ('US','CA','DE','FR','GB')) = 0, 'PASS', 'FAIL'),
         COUNT_IF(COUNTRY NOT IN ('US','CA','DE','FR','GB'))::VARCHAR
  FROM RETAIL_DEMO_DB.STAGING.ORDERS_CLEAN
  UNION ALL
  SELECT 'T4 unit price is plausible (under 500 USD)',
         IFF(COUNT_IF(UNIT_PRICE > 500) = 0, 'PASS', 'FAIL'), COUNT_IF(UNIT_PRICE > 500)::VARCHAR
  FROM RETAIL_DEMO_DB.STAGING.ORDERS_CLEAN
  UNION ALL
  SELECT 'T5 curated revenue equals staging revenue (30 days)',
         IFF(ABS(s - c) < 0.01, 'PASS', 'FAIL'), 'staging ' || s::VARCHAR || ' curated ' || c::VARCHAR
  FROM (
    SELECT (SELECT COALESCE(SUM(AMOUNT), 0) FROM RETAIL_DEMO_DB.STAGING.ORDERS_CLEAN
             WHERE STATUS IN ('COMPLETED','SHIPPED') AND ORDER_DATE >= DATEADD('day', -30, CURRENT_DATE())) AS s,
           (SELECT COALESCE(SUM(REVENUE), 0) FROM RETAIL_DEMO_DB.CURATED.DAILY_SALES
             WHERE ORDER_DATE >= DATEADD('day', -30, CURRENT_DATE())) AS c
  )
  UNION ALL
  SELECT 'T6 latest data-quality run has no failed check',
         IFF(COUNT_IF(d.STATUS = 'FAIL') = 0, 'PASS', 'FAIL'),
         COUNT_IF(d.STATUS = 'FAIL')::VARCHAR || ' failed in run ' || COALESCE(MAX(d.RUN_ID), 'none')
  FROM RETAIL_DEMO_DB.OPS.DQ_RESULTS d JOIN latest_run l ON d.RUN_ID = l.RUN_ID
  UNION ALL
  SELECT 'T7 average order amount is similar for every source system',
         IFF(MAX(a) / NULLIF(MIN(a), 0) < 3, 'PASS', 'FAIL'),
         'min ' || ROUND(MIN(a), 2)::VARCHAR || ' max ' || ROUND(MAX(a), 2)::VARCHAR
  FROM (SELECT AVG(AMOUNT) AS a FROM RETAIL_DEMO_DB.STAGING.ORDERS_CLEAN GROUP BY SOURCE_SYSTEM)
)
SELECT * FROM tests ORDER BY TEST_NAME;
