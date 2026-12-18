-- ETL/file_receipt/90_regression.sql
-- Regression harness: one query, one row per invariant, PASS or FAIL. Read only. Run as DEMO_ETL_ROLE
-- (or DEMO_AGENT_ROLE, which can read every table used here). Run it before and after any change.

USE ROLE DEMO_ETL_ROLE;
USE WAREHOUSE DEMO_ETL_WH;
USE DATABASE RETAIL_DEMO_DB;

WITH tests AS (
  SELECT 'T1 no duplicate file names in OPS.FILE_RECEIPT' AS TEST_NAME,
         IFF(COUNT(*) = COUNT(DISTINCT FILE_NAME), 'PASS', 'FAIL') AS RESULT,
         (COUNT(*) - COUNT(DISTINCT FILE_NAME))::VARCHAR AS DETAIL
  FROM RETAIL_DEMO_DB.OPS.FILE_RECEIPT
)
SELECT * FROM tests ORDER BY TEST_NAME;
