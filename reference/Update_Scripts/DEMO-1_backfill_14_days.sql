-- Update_Scripts/DEMO-1_backfill_14_days.sql   (reference solution; ONE-TIME, run by a person after DEMO-1 is merged and deployed)
-- Loads 14 days of history through the pipeline. Run as DEMO_ETL_ROLE.
-- Dry run first: nothing is changed by the two queries marked READ ONLY.

USE ROLE DEMO_ETL_ROLE;
USE WAREHOUSE DEMO_ETL_WH;
USE DATABASE RETAIL_DEMO_DB;

-- READ ONLY: the target must be empty (a backfill on top of data would double count)
SELECT COUNT(*) AS rows_in_orders_clean FROM RETAIL_DEMO_DB.STAGING.ORDERS_CLEAN;

-- For each of the 14 days ending the day before yesterday, the source drops a file and it is ingested.
-- The daily task will produce yesterday's file later, so history and the live run do not overlap.
EXECUTE IMMEDIATE $$
DECLARE
  d DATE;
BEGIN
  FOR k IN REVERSE 2 TO 15 DO
    d := DATEADD('day', -k, CURRENT_DATE());
    CALL RETAIL_DEMO_DB.RAW.SP_SOURCE_EXPORT(:d, 300);
    CALL RETAIL_DEMO_DB.OPS.SP_INGEST('BACKFILL');
  END FOR;
  CALL RETAIL_DEMO_DB.OPS.SP_CLEAN_MERGE('BACKFILL');
  CALL RETAIL_DEMO_DB.OPS.SP_DAILY_SALES('BACKFILL');
  CALL RETAIL_DEMO_DB.OPS.SP_DQ_CHECK('BACKFILL');
  RETURN 'backfill loaded';
END;
$$;

-- READ ONLY: expect about 4,300 orders, 14 days, all checks PASS.
SELECT COUNT(*) AS orders, COUNT(DISTINCT ORDER_DATE) AS days, MIN(ORDER_DATE) AS first_day, MAX(ORDER_DATE) AS last_day
FROM RETAIL_DEMO_DB.STAGING.ORDERS_CLEAN;

SELECT CHECK_NAME, STATUS, OBSERVED, EXPECTED FROM RETAIL_DEMO_DB.OPS.DQ_RESULTS WHERE RUN_ID = 'BACKFILL' ORDER BY CHECK_NAME;
