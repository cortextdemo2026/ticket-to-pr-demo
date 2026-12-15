-- Trigger the incident. Run as DEMO_ETL_ROLE, after the pipeline is deployed and the 14 days of history are loaded.
-- Used live in the root-cause part of the demo. Not part of the environment setup.
--
-- What happens: the European point-of-sale feed starts sending unit prices in cents and labels the
-- currency USD_CENTS. The pipeline does not know that code, loads the numbers as dollars, and the
-- curated revenue for DE, FR and GB is inflated by 100x for that day. No task fails.

USE ROLE DEMO_ETL_ROLE;
USE WAREHOUSE DEMO_ETL_WH;
USE DATABASE RETAIL_DEMO_DB;

-- 1) The source changes its behaviour.
UPDATE RETAIL_DEMO_DB.RAW.SOURCE_SIMULATOR_CONFIG
   SET SETTING_VALUE = 'TRUE', UPDATED_AT = SYSDATE()
 WHERE SETTING_NAME = 'EU_POS_SENDS_CENTS';

-- 2) The source drops yesterday's file, then the daily pipeline runs (what 05:00 and 06:00 would do).
CALL RETAIL_DEMO_DB.RAW.SP_SOURCE_EXPORT(DATEADD('day', -1, CURRENT_DATE()), 300);
EXECUTE TASK RETAIL_DEMO_DB.OPS.T_INGEST;

-- 3) Wait about a minute, then check the run. Every task shows SUCCEEDED.
SELECT NAME, STATE, SCHEDULED_TIME, COMPLETED_TIME, ERROR_MESSAGE
FROM TABLE(RETAIL_DEMO_DB.INFORMATION_SCHEMA.TASK_HISTORY(SCHEDULED_TIME_RANGE_START => DATEADD('hour', -1, CURRENT_TIMESTAMP())))
ORDER BY SCHEDULED_TIME DESC
LIMIT 10;

-- 4) The source goes back to normal (the bad file stays in the pipeline).
UPDATE RETAIL_DEMO_DB.RAW.SOURCE_SIMULATOR_CONFIG
   SET SETTING_VALUE = 'FALSE', UPDATED_AT = SYSDATE()
 WHERE SETTING_NAME = 'EU_POS_SENDS_CENTS';

-- 5) What the business sees, and what the checks recorded.
SELECT ORDER_DATE, COUNTRY, SUM(REVENUE) AS REVENUE
FROM RETAIL_DEMO_DB.CURATED.DAILY_SALES
WHERE ORDER_DATE >= DATEADD('day', -3, CURRENT_DATE())
GROUP BY ORDER_DATE, COUNTRY ORDER BY ORDER_DATE DESC, COUNTRY;

SELECT RUN_ID, CHECK_NAME, STATUS, OBSERVED, DETAIL
FROM RETAIL_DEMO_DB.OPS.DQ_RESULTS
WHERE STATUS = 'FAIL' ORDER BY CHECKED_AT DESC;

-- Questions for the agent (as DEMO_ANALYST_ROLE):
--   Revenue for Germany jumped yesterday. Why?
--   Which source system and file caused the failed check, and what changed in the data?
