-- ETL/country/90_regression.sql
-- Regression harness: one query, one row per invariant, PASS or FAIL. Read only. Run as DEMO_ETL_ROLE
-- (or DEMO_AGENT_ROLE, which can read every table used here). Run it before and after any change.

USE ROLE DEMO_ETL_ROLE;
USE WAREHOUSE DEMO_ETL_WH;
USE DATABASE RETAIL_DEMO_DB;

WITH tests AS (
  SELECT 'T1 exactly 5 rows, upper case codes, no blank names' AS TEST_NAME,
         IFF(COUNT(*) = 5
               AND COUNT_IF(COUNTRY_CODE <> UPPER(COUNTRY_CODE)) = 0
               AND COUNT_IF(COUNTRY_NAME IS NULL OR TRIM(COUNTRY_NAME) = '') = 0,
             'PASS', 'FAIL') AS RESULT,
         'rows ' || COUNT(*)::VARCHAR
           || ', not upper case ' || COUNT_IF(COUNTRY_CODE <> UPPER(COUNTRY_CODE))::VARCHAR
           || ', blank names ' || COUNT_IF(COUNTRY_NAME IS NULL OR TRIM(COUNTRY_NAME) = '')::VARCHAR AS DETAIL
  FROM RETAIL_DEMO_DB.CURATED.COUNTRY
)
SELECT * FROM tests ORDER BY TEST_NAME;
