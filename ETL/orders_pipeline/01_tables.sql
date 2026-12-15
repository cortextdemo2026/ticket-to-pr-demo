-- ETL/orders_pipeline/01_tables.sql
-- Orders pipeline: file formats, stage, tables, stream.   Run as DEMO_ETL_ROLE.
--
-- Flow:  source files -> @RAW.ORDERS_STAGE -> RAW.ORDERS_RAW -> (stream) -> STAGING.ORDERS_CLEAN -> CURATED.DAILY_SALES
--        every step writes OPS.RUN_LOG, the last step writes OPS.DQ_RESULTS.

USE ROLE DEMO_ETL_ROLE;
USE WAREHOUSE DEMO_ETL_WH;
USE DATABASE RETAIL_DEMO_DB;

-- ---------------------------------------------------------------- file formats and stage
CREATE OR REPLACE FILE FORMAT RETAIL_DEMO_DB.RAW.FF_ORDERS_UNLOAD
  TYPE = CSV FIELD_OPTIONALLY_ENCLOSED_BY = '"' COMPRESSION = NONE;

CREATE OR REPLACE FILE FORMAT RETAIL_DEMO_DB.RAW.FF_ORDERS_LOAD
  TYPE = CSV FIELD_OPTIONALLY_ENCLOSED_BY = '"' SKIP_HEADER = 1 COMPRESSION = NONE;

CREATE STAGE IF NOT EXISTS RETAIL_DEMO_DB.RAW.ORDERS_STAGE
  COMMENT = 'Landing files from the (simulated) order source system, folder inbound/';

-- ---------------------------------------------------------------- RAW: exactly what the source sent (all text)
CREATE TABLE IF NOT EXISTS RETAIL_DEMO_DB.RAW.ORDERS_RAW (
  ORDER_ID      VARCHAR,
  CUSTOMER_ID   VARCHAR,
  ORDER_TS      VARCHAR,
  COUNTRY       VARCHAR,
  CATEGORY      VARCHAR,
  QUANTITY      VARCHAR,
  UNIT_PRICE    VARCHAR,
  CURRENCY      VARCHAR,
  STATUS        VARCHAR,
  SOURCE_SYSTEM VARCHAR,
  SOURCE_FILE   VARCHAR,
  LOADED_AT     TIMESTAMP_NTZ DEFAULT SYSDATE()
) COMMENT = 'Rows as sent by the source, one row per line of each landed file (duplicates possible)';

-- Switches for the source simulator. The incident script flips one of them.
CREATE TABLE IF NOT EXISTS RETAIL_DEMO_DB.RAW.SOURCE_SIMULATOR_CONFIG (
  SETTING_NAME  VARCHAR,
  SETTING_VALUE VARCHAR,
  UPDATED_AT    TIMESTAMP_NTZ DEFAULT SYSDATE()
) COMMENT = 'Demo only: lets the simulated source system misbehave on demand';

MERGE INTO RETAIL_DEMO_DB.RAW.SOURCE_SIMULATOR_CONFIG t
USING (SELECT 'EU_POS_SENDS_CENTS' AS SETTING_NAME, 'FALSE' AS SETTING_VALUE) s
  ON t.SETTING_NAME = s.SETTING_NAME
WHEN NOT MATCHED THEN INSERT (SETTING_NAME, SETTING_VALUE) VALUES (s.SETTING_NAME, s.SETTING_VALUE);

-- Change capture for the clean step: new RAW rows only.
CREATE STREAM IF NOT EXISTS RETAIL_DEMO_DB.RAW.ORDERS_RAW_STREAM
  ON TABLE RETAIL_DEMO_DB.RAW.ORDERS_RAW APPEND_ONLY = TRUE;

-- ---------------------------------------------------------------- STAGING: typed, deduplicated, one row per order
CREATE TABLE IF NOT EXISTS RETAIL_DEMO_DB.STAGING.ORDERS_CLEAN (
  ORDER_ID      VARCHAR       NOT NULL,
  CUSTOMER_ID   VARCHAR,
  ORDER_TS      TIMESTAMP_NTZ,
  ORDER_DATE    DATE,
  COUNTRY       VARCHAR,
  CATEGORY      VARCHAR,
  QUANTITY      NUMBER(10,0),
  UNIT_PRICE    NUMBER(12,2),
  AMOUNT        NUMBER(14,2),   -- QUANTITY * UNIT_PRICE
  CURRENCY      VARCHAR,        -- as sent by the source
  STATUS        VARCHAR,
  SOURCE_SYSTEM VARCHAR,
  SOURCE_FILE   VARCHAR,
  LOADED_AT     TIMESTAMP_NTZ,
  CONSTRAINT PK_ORDERS_CLEAN PRIMARY KEY (ORDER_ID)
) COMMENT = 'One row per order. Built by OPS.SP_CLEAN_MERGE';

CREATE TABLE IF NOT EXISTS RETAIL_DEMO_DB.STAGING.ORDERS_REJECTED (
  ORDER_ID      VARCHAR,
  SOURCE_FILE   VARCHAR,
  REASON        VARCHAR,
  RAW_ROW       VARIANT,
  REJECTED_AT   TIMESTAMP_NTZ DEFAULT SYSDATE()
) COMMENT = 'Rows that could not be typed (missing key, bad number or timestamp)';

-- ---------------------------------------------------------------- CURATED
CREATE TABLE IF NOT EXISTS RETAIL_DEMO_DB.CURATED.DAILY_SALES (
  ORDER_DATE  DATE,
  COUNTRY     VARCHAR,
  CATEGORY    VARCHAR,
  ORDERS      NUMBER(10,0),
  UNITS       NUMBER(12,0),
  REVENUE     NUMBER(16,2),   -- COMPLETED and SHIPPED orders only
  REFRESHED_AT TIMESTAMP_NTZ DEFAULT SYSDATE(),
  CONSTRAINT PK_DAILY_SALES PRIMARY KEY (ORDER_DATE, COUNTRY, CATEGORY)
) COMMENT = 'Daily revenue by country and category. Rebuilt for a rolling 30 day window by OPS.SP_DAILY_SALES';

-- ---------------------------------------------------------------- OPS: logs
CREATE TABLE IF NOT EXISTS RETAIL_DEMO_DB.OPS.RUN_LOG (
  RUN_ID        VARCHAR,
  STEP          VARCHAR,
  STATUS        VARCHAR,        -- OK, WARN, FAILED
  ROWS_AFFECTED NUMBER,
  MESSAGE       VARCHAR,
  LOGGED_AT     TIMESTAMP_NTZ DEFAULT SYSDATE()
) COMMENT = 'One row per pipeline step per run';

CREATE TABLE IF NOT EXISTS RETAIL_DEMO_DB.OPS.DQ_RESULTS (
  RUN_ID     VARCHAR,
  CHECK_NAME VARCHAR,
  STATUS     VARCHAR,           -- PASS or FAIL
  OBSERVED   VARCHAR,
  EXPECTED   VARCHAR,
  DETAIL     VARCHAR,
  CHECKED_AT TIMESTAMP_NTZ DEFAULT SYSDATE()
) COMMENT = 'Data-quality check results written by OPS.SP_DQ_CHECK';
