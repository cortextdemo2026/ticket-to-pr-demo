-- 03  Build the pipeline, then load 14 days of history through it. Run as DEMO_ETL_ROLE after 02.
-- Run the three ETL files first (in this order), then the baseline block below:
--     ETL/orders_pipeline/01_tables.sql
--     ETL/orders_pipeline/02_procedures.sql
--     ETL/orders_pipeline/03_tasks.sql

USE ROLE DEMO_ETL_ROLE;
USE WAREHOUSE DEMO_ETL_WH;
USE DATABASE RETAIL_DEMO_DB;

-- Backfill: for each of the 14 days ending the day before yesterday, the source drops a file and it is ingested.
-- The daily task will produce yesterday's file later, so history and live run do not overlap.
EXECUTE IMMEDIATE $$
DECLARE
  d DATE;
BEGIN
  FOR k IN REVERSE 2 TO 15 DO
    d := DATEADD('day', -k, CURRENT_DATE());
    CALL RETAIL_DEMO_DB.OPS.SP_SOURCE_EXPORT('BASELINE', :d, 300);
    CALL RETAIL_DEMO_DB.OPS.SP_INGEST('BASELINE');
  END FOR;
  CALL RETAIL_DEMO_DB.OPS.SP_CLEAN_MERGE('BASELINE');
  CALL RETAIL_DEMO_DB.OPS.SP_DAILY_SALES('BASELINE');
  CALL RETAIL_DEMO_DB.OPS.SP_DQ_CHECK('BASELINE');
  RETURN 'baseline loaded';
END;
$$;

-- Expect: about 4,300 orders, 14 days, all checks PASS.
SELECT COUNT(*) AS orders, COUNT(DISTINCT ORDER_DATE) AS days, MIN(ORDER_DATE) AS first_day, MAX(ORDER_DATE) AS last_day
FROM RETAIL_DEMO_DB.STAGING.ORDERS_CLEAN;

SELECT CHECK_NAME, STATUS, OBSERVED, EXPECTED FROM RETAIL_DEMO_DB.OPS.DQ_RESULTS WHERE RUN_ID = 'BASELINE' ORDER BY CHECK_NAME;
