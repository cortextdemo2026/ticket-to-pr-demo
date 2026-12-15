-- 03  The simulated source system. Run as DEMO_ETL_ROLE after 02.
--
-- This is part of the ENVIRONMENT, not of the pipeline. It plays the retail company's order system:
-- once a day it drops one CSV file of yesterday's orders into @RETAIL_DEMO_DB.RAW.ORDERS_STAGE/inbound/.
-- The pipeline (built live from the Jira story DEMO-1) starts at that file.
--
-- File layout (header row, then one line per order, 10 columns, all text):
--   ORDER_ID, CUSTOMER_ID, ORDER_TS, COUNTRY, CATEGORY, QUANTITY, UNIT_PRICE, CURRENCY, STATUS, SOURCE_SYSTEM
-- File name: orders_YYYYMMDD_<time>.csv. About 2% of the orders are sent twice (the pipeline must deduplicate).
-- Some country codes arrive in lower case.
--
-- To start an incident the demo script flips a setting in RAW.SOURCE_SIMULATOR_CONFIG; see demo_scripts/trigger_incident.sql.

USE ROLE DEMO_ETL_ROLE;
USE WAREHOUSE DEMO_ETL_WH;
USE DATABASE RETAIL_DEMO_DB;

CREATE OR REPLACE FILE FORMAT RETAIL_DEMO_DB.RAW.FF_ORDERS_UNLOAD
  TYPE = CSV FIELD_OPTIONALLY_ENCLOSED_BY = '"' COMPRESSION = NONE;

CREATE STAGE IF NOT EXISTS RETAIL_DEMO_DB.RAW.ORDERS_STAGE
  COMMENT = 'Landing files from the (simulated) order source system, folder inbound/';

CREATE TABLE IF NOT EXISTS RETAIL_DEMO_DB.RAW.SOURCE_SIMULATOR_CONFIG (
  SETTING_NAME  VARCHAR,
  SETTING_VALUE VARCHAR,
  UPDATED_AT    TIMESTAMP_NTZ DEFAULT SYSDATE()
) COMMENT = 'Demo only: lets the simulated source system misbehave on demand';

MERGE INTO RETAIL_DEMO_DB.RAW.SOURCE_SIMULATOR_CONFIG t
USING (SELECT 'EU_POS_SENDS_CENTS' AS SETTING_NAME, 'FALSE' AS SETTING_VALUE) s
  ON t.SETTING_NAME = s.SETTING_NAME
WHEN NOT MATCHED THEN INSERT (SETTING_NAME, SETTING_VALUE) VALUES (s.SETTING_NAME, s.SETTING_VALUE);

-- Writes one file for P_BATCH_DATE with P_ORDER_COUNT orders (before the 2% re-sends). Returns "<file> (<rows> rows)".
-- Deterministic: the same date always gives the same orders, so the demo is repeatable.
CREATE OR REPLACE PROCEDURE RETAIL_DEMO_DB.RAW.SP_SOURCE_EXPORT(P_BATCH_DATE DATE, P_ORDER_COUNT NUMBER)
  RETURNS VARCHAR
  LANGUAGE SQL
  EXECUTE AS OWNER
AS
$$
DECLARE
  defect_rows NUMBER DEFAULT 0;
  defect      BOOLEAN DEFAULT FALSE;
  n_rows      NUMBER DEFAULT 0;
  file_name   VARCHAR;
  stmt        VARCHAR;
BEGIN
  SELECT COUNT(*) INTO :defect_rows
    FROM RETAIL_DEMO_DB.RAW.SOURCE_SIMULATOR_CONFIG
   WHERE SETTING_NAME = 'EU_POS_SENDS_CENTS' AND SETTING_VALUE = 'TRUE';
  defect := (defect_rows > 0);

  CREATE OR REPLACE TEMPORARY TABLE RETAIL_DEMO_DB.RAW.TMP_SOURCE_BATCH (
    ORDER_ID VARCHAR, CUSTOMER_ID VARCHAR, ORDER_TS VARCHAR, COUNTRY VARCHAR, CATEGORY VARCHAR,
    QUANTITY VARCHAR, UNIT_PRICE VARCHAR, CURRENCY VARCHAR, STATUS VARCHAR, SOURCE_SYSTEM VARCHAR);

  INSERT INTO RETAIL_DEMO_DB.RAW.TMP_SOURCE_BATCH
  WITH g AS (
    SELECT SEQ4() + 1 AS n FROM TABLE(GENERATOR(ROWCOUNT => 3000))
  ),
  r AS (
    SELECT n,
      GET(ARRAY_CONSTRUCT('US','CA','DE','FR','GB'), ABS(HASH(:P_BATCH_DATE, n, 'country')) % 5)::VARCHAR AS country,
      GET(ARRAY_CONSTRUCT('Electronics','Home','Apparel','Grocery','Toys'), ABS(HASH(:P_BATCH_DATE, n, 'cat')) % 5)::VARCHAR AS category,
      1 + ABS(HASH(:P_BATCH_DATE, n, 'qty')) % 4        AS qty,
      ABS(HASH(:P_BATCH_DATE, n, 'price')) % 41         AS price_jitter,
      ABS(HASH(:P_BATCH_DATE, n, 'status')) % 100       AS status_roll,
      ABS(HASH(:P_BATCH_DATE, n, 'channel')) % 10       AS channel_roll,
      ABS(HASH(:P_BATCH_DATE, n, 'sec')) % 86400        AS sec,
      ABS(HASH(n, 'customer')) % 500                    AS cust
    FROM g
    WHERE n <= :P_ORDER_COUNT
  ),
  b AS (
    SELECT r.*,
      IFF(channel_roll < 4, 'WEB', IFF(country IN ('US','CA'), 'POS_US', 'POS_EU')) AS source_system,
      ROUND(CASE category WHEN 'Electronics' THEN 120 WHEN 'Home' THEN 45 WHEN 'Apparel' THEN 35
                          WHEN 'Grocery' THEN 12 ELSE 25 END * (0.8 + price_jitter / 100), 2) AS price_usd
    FROM r
  ),
  f AS (
    SELECT n,
      'O' || TO_CHAR(:P_BATCH_DATE, 'YYYYMMDD') || '-' || LPAD(n::VARCHAR, 5, '0')                    AS order_id,
      'C' || LPAD(cust::VARCHAR, 4, '0')                                                              AS customer_id,
      TO_CHAR(DATEADD('second', sec, :P_BATCH_DATE::TIMESTAMP_NTZ), 'YYYY-MM-DD HH24:MI:SS')          AS order_ts,
      IFF(n % 17 = 0, LOWER(country), country)                                                        AS country,
      category,
      qty::VARCHAR                                                                                    AS quantity,
      IFF(:defect AND source_system = 'POS_EU', ROUND(price_usd * 100, 0), price_usd)::VARCHAR        AS unit_price,
      IFF(:defect AND source_system = 'POS_EU', 'USD_CENTS', 'USD')                                   AS currency,
      IFF(status_roll < 8, 'CANCELLED', IFF(status_roll < 12, 'RETURNED', IFF(status_roll < 40, 'SHIPPED', 'COMPLETED'))) AS status,
      source_system
    FROM b
  )
  SELECT order_id, customer_id, order_ts, country, category, quantity, unit_price, currency, status, source_system FROM f
  UNION ALL
  -- the source re-sends about 2% of its orders: the pipeline must deduplicate
  SELECT order_id, customer_id, order_ts, country, category, quantity, unit_price, currency, status, source_system FROM f WHERE n % 50 = 0;

  SELECT COUNT(*) INTO :n_rows FROM RETAIL_DEMO_DB.RAW.TMP_SOURCE_BATCH;

  file_name := 'orders_' || TO_CHAR(:P_BATCH_DATE, 'YYYYMMDD') || '_' || TO_CHAR(SYSDATE(), 'HH24MISSFF3') || '.csv';
  stmt := 'COPY INTO @RETAIL_DEMO_DB.RAW.ORDERS_STAGE/inbound/' || file_name
       || ' FROM RETAIL_DEMO_DB.RAW.TMP_SOURCE_BATCH'
       || ' FILE_FORMAT = (FORMAT_NAME = ''RETAIL_DEMO_DB.RAW.FF_ORDERS_UNLOAD'')'
       || ' HEADER = TRUE SINGLE = TRUE OVERWRITE = TRUE';
  EXECUTE IMMEDIATE :stmt;

  RETURN file_name || ' (' || n_rows || ' rows)';
END;
$$;

-- The source system's own daily schedule (05:00 UTC, an hour before the pipeline). Left SUSPENDED:
-- the demo drops files on demand with  CALL RETAIL_DEMO_DB.RAW.SP_SOURCE_EXPORT(<date>, 300)  or  EXECUTE TASK.
CREATE OR REPLACE TASK RETAIL_DEMO_DB.RAW.T_SOURCE_DROP
  WAREHOUSE = DEMO_ETL_WH
  SCHEDULE  = 'USING CRON 0 5 * * * UTC'
  COMMENT   = 'The simulated order system drops yesterday''s orders file (part of the environment, not of the pipeline)'
AS
  CALL RETAIL_DEMO_DB.RAW.SP_SOURCE_EXPORT(DATEADD('day', -1, CURRENT_DATE()), 300);

-- Smoke test: one small file for today, then list it. (Removes itself from the way: files for other dates are separate.)
CALL RETAIL_DEMO_DB.RAW.SP_SOURCE_EXPORT(DATEADD('day', -1, CURRENT_DATE()), 5);
LIST @RETAIL_DEMO_DB.RAW.ORDERS_STAGE/inbound/;
-- Remove the smoke-test file so the pipeline's first load sees only the files the demo drops on purpose.
REMOVE @RETAIL_DEMO_DB.RAW.ORDERS_STAGE/inbound/;
