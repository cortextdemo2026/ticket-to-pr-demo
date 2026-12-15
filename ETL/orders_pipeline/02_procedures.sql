-- ETL/orders_pipeline/02_procedures.sql
-- Pipeline procedures (Snowflake Scripting). Run as DEMO_ETL_ROLE after 01_tables.sql.
-- Every procedure logs to OPS.RUN_LOG and re-raises on error, so a failed step fails the task.

USE ROLE DEMO_ETL_ROLE;
USE WAREHOUSE DEMO_ETL_WH;
USE DATABASE RETAIL_DEMO_DB;

-- ---------------------------------------------------------------- logging helper
CREATE OR REPLACE PROCEDURE RETAIL_DEMO_DB.OPS.SP_LOG(
    P_RUN_ID VARCHAR, P_STEP VARCHAR, P_STATUS VARCHAR, P_ROWS NUMBER, P_MESSAGE VARCHAR)
  RETURNS VARCHAR
  LANGUAGE SQL
  EXECUTE AS OWNER
AS
$$
BEGIN
  INSERT INTO RETAIL_DEMO_DB.OPS.RUN_LOG (RUN_ID, STEP, STATUS, ROWS_AFFECTED, MESSAGE)
  VALUES (:P_RUN_ID, :P_STEP, :P_STATUS, :P_ROWS, :P_MESSAGE);
  RETURN 'logged';
END;
$$;

-- ---------------------------------------------------------------- 1. the (simulated) source system drops a file
CREATE OR REPLACE PROCEDURE RETAIL_DEMO_DB.OPS.SP_SOURCE_EXPORT(
    P_RUN_ID VARCHAR, P_BATCH_DATE DATE, P_ORDER_COUNT NUMBER)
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
  err         VARCHAR;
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
  -- the source re-sends about 2% of its orders: the clean step must deduplicate
  SELECT order_id, customer_id, order_ts, country, category, quantity, unit_price, currency, status, source_system FROM f WHERE n % 50 = 0;

  SELECT COUNT(*) INTO :n_rows FROM RETAIL_DEMO_DB.RAW.TMP_SOURCE_BATCH;

  file_name := 'orders_' || TO_CHAR(:P_BATCH_DATE, 'YYYYMMDD') || '_' || TO_CHAR(SYSDATE(), 'HH24MISSFF3') || '.csv';
  stmt := 'COPY INTO @RETAIL_DEMO_DB.RAW.ORDERS_STAGE/inbound/' || file_name
       || ' FROM RETAIL_DEMO_DB.RAW.TMP_SOURCE_BATCH'
       || ' FILE_FORMAT = (FORMAT_NAME = ''RETAIL_DEMO_DB.RAW.FF_ORDERS_UNLOAD'')'
       || ' HEADER = TRUE SINGLE = TRUE OVERWRITE = TRUE';
  EXECUTE IMMEDIATE :stmt;

  CALL RETAIL_DEMO_DB.OPS.SP_LOG(:P_RUN_ID, 'SOURCE_EXPORT', 'OK', :n_rows, :file_name);
  RETURN file_name || ' (' || n_rows || ' rows)';
EXCEPTION
  WHEN OTHER THEN
    err := SQLERRM;
    CALL RETAIL_DEMO_DB.OPS.SP_LOG(:P_RUN_ID, 'SOURCE_EXPORT', 'FAILED', 0, :err);
    RAISE;
END;
$$;

-- ---------------------------------------------------------------- 2. load landed files into RAW
CREATE OR REPLACE PROCEDURE RETAIL_DEMO_DB.OPS.SP_INGEST(P_RUN_ID VARCHAR)
  RETURNS VARCHAR
  LANGUAGE SQL
  EXECUTE AS OWNER
AS
$$
DECLARE
  started TIMESTAMP_NTZ;
  loaded  NUMBER DEFAULT 0;
  err     VARCHAR;
BEGIN
  started := SYSDATE();

  -- COPY INTO remembers which files it loaded, so re-running never loads a file twice.
  COPY INTO RETAIL_DEMO_DB.RAW.ORDERS_RAW
    (ORDER_ID, CUSTOMER_ID, ORDER_TS, COUNTRY, CATEGORY, QUANTITY, UNIT_PRICE, CURRENCY, STATUS, SOURCE_SYSTEM, SOURCE_FILE)
  FROM (
    SELECT t.$1, t.$2, t.$3, t.$4, t.$5, t.$6, t.$7, t.$8, t.$9, t.$10, METADATA$FILENAME
    FROM @RETAIL_DEMO_DB.RAW.ORDERS_STAGE/inbound/ t
  )
  FILE_FORMAT = (FORMAT_NAME = 'RETAIL_DEMO_DB.RAW.FF_ORDERS_LOAD')
  ON_ERROR = ABORT_STATEMENT;

  SELECT COUNT(*) INTO :loaded FROM RETAIL_DEMO_DB.RAW.ORDERS_RAW WHERE LOADED_AT >= :started;
  CALL RETAIL_DEMO_DB.OPS.SP_LOG(:P_RUN_ID, 'INGEST', 'OK', :loaded, 'rows loaded into RAW.ORDERS_RAW');
  RETURN 'loaded ' || loaded;
EXCEPTION
  WHEN OTHER THEN
    err := SQLERRM;
    CALL RETAIL_DEMO_DB.OPS.SP_LOG(:P_RUN_ID, 'INGEST', 'FAILED', 0, :err);
    RAISE;
END;
$$;

-- ---------------------------------------------------------------- 3. type, deduplicate, merge into STAGING
CREATE OR REPLACE PROCEDURE RETAIL_DEMO_DB.OPS.SP_CLEAN_MERGE(P_RUN_ID VARCHAR)
  RETURNS VARCHAR
  LANGUAGE SQL
  EXECUTE AS OWNER
AS
$$
DECLARE
  n_new      NUMBER DEFAULT 0;
  n_rejected NUMBER DEFAULT 0;
  n_merged   NUMBER DEFAULT 0;
  msg        VARCHAR;
  err        VARCHAR;
BEGIN
  -- Reading the stream into a temp table consumes it exactly once.
  CREATE OR REPLACE TEMPORARY TABLE RETAIL_DEMO_DB.OPS.TMP_NEW_ORDERS AS
    SELECT ORDER_ID, CUSTOMER_ID, ORDER_TS, COUNTRY, CATEGORY, QUANTITY, UNIT_PRICE, CURRENCY, STATUS,
           SOURCE_SYSTEM, SOURCE_FILE, LOADED_AT
    FROM RETAIL_DEMO_DB.RAW.ORDERS_RAW_STREAM;

  SELECT COUNT(*) INTO :n_new FROM RETAIL_DEMO_DB.OPS.TMP_NEW_ORDERS;

  INSERT INTO RETAIL_DEMO_DB.STAGING.ORDERS_REJECTED (ORDER_ID, SOURCE_FILE, REASON, RAW_ROW)
    SELECT ORDER_ID, SOURCE_FILE,
           IFF(ORDER_ID IS NULL, 'missing order_id',
             IFF(TRY_TO_TIMESTAMP_NTZ(ORDER_TS) IS NULL, 'bad order_ts',
               IFF(TRY_TO_NUMBER(QUANTITY) IS NULL, 'bad quantity', 'bad unit_price'))),
           OBJECT_CONSTRUCT_KEEP_NULL(*)
    FROM RETAIL_DEMO_DB.OPS.TMP_NEW_ORDERS
    WHERE ORDER_ID IS NULL
       OR TRY_TO_TIMESTAMP_NTZ(ORDER_TS) IS NULL
       OR TRY_TO_NUMBER(QUANTITY) IS NULL
       OR TRY_TO_DECIMAL(UNIT_PRICE, 12, 2) IS NULL;
  n_rejected := SQLROWCOUNT;

  MERGE INTO RETAIL_DEMO_DB.STAGING.ORDERS_CLEAN t
  USING (
    SELECT ORDER_ID,
           CUSTOMER_ID,
           TRY_TO_TIMESTAMP_NTZ(ORDER_TS)                                   AS ORDER_TS,
           TRY_TO_TIMESTAMP_NTZ(ORDER_TS)::DATE                             AS ORDER_DATE,
           UPPER(TRIM(COUNTRY))                                             AS COUNTRY,
           TRIM(CATEGORY)                                                   AS CATEGORY,
           TRY_TO_NUMBER(QUANTITY)                                          AS QUANTITY,
           TRY_TO_DECIMAL(UNIT_PRICE, 12, 2)                                AS UNIT_PRICE,
           TRY_TO_NUMBER(QUANTITY) * TRY_TO_DECIMAL(UNIT_PRICE, 12, 2)      AS AMOUNT,
           CURRENCY,
           UPPER(TRIM(STATUS))                                              AS STATUS,
           SOURCE_SYSTEM,
           SOURCE_FILE,
           LOADED_AT
    FROM RETAIL_DEMO_DB.OPS.TMP_NEW_ORDERS
    WHERE ORDER_ID IS NOT NULL
      AND TRY_TO_TIMESTAMP_NTZ(ORDER_TS) IS NOT NULL
      AND TRY_TO_NUMBER(QUANTITY) IS NOT NULL
      AND TRY_TO_DECIMAL(UNIT_PRICE, 12, 2) IS NOT NULL
    QUALIFY ROW_NUMBER() OVER (PARTITION BY ORDER_ID ORDER BY LOADED_AT DESC, SOURCE_FILE DESC) = 1
  ) s
  ON t.ORDER_ID = s.ORDER_ID
  WHEN MATCHED AND s.LOADED_AT > t.LOADED_AT THEN UPDATE SET
       t.CUSTOMER_ID = s.CUSTOMER_ID, t.ORDER_TS = s.ORDER_TS, t.ORDER_DATE = s.ORDER_DATE, t.COUNTRY = s.COUNTRY,
       t.CATEGORY = s.CATEGORY, t.QUANTITY = s.QUANTITY, t.UNIT_PRICE = s.UNIT_PRICE, t.AMOUNT = s.AMOUNT,
       t.CURRENCY = s.CURRENCY, t.STATUS = s.STATUS, t.SOURCE_SYSTEM = s.SOURCE_SYSTEM,
       t.SOURCE_FILE = s.SOURCE_FILE, t.LOADED_AT = s.LOADED_AT
  WHEN NOT MATCHED THEN INSERT
       (ORDER_ID, CUSTOMER_ID, ORDER_TS, ORDER_DATE, COUNTRY, CATEGORY, QUANTITY, UNIT_PRICE, AMOUNT, CURRENCY, STATUS,
        SOURCE_SYSTEM, SOURCE_FILE, LOADED_AT)
       VALUES
       (s.ORDER_ID, s.CUSTOMER_ID, s.ORDER_TS, s.ORDER_DATE, s.COUNTRY, s.CATEGORY, s.QUANTITY, s.UNIT_PRICE, s.AMOUNT,
        s.CURRENCY, s.STATUS, s.SOURCE_SYSTEM, s.SOURCE_FILE, s.LOADED_AT);
  n_merged := SQLROWCOUNT;

  msg := 'new raw rows ' || n_new || ', rejected ' || n_rejected || ', merged ' || n_merged;
  CALL RETAIL_DEMO_DB.OPS.SP_LOG(:P_RUN_ID, 'CLEAN_MERGE', 'OK', :n_merged, :msg);
  RETURN msg;
EXCEPTION
  WHEN OTHER THEN
    err := SQLERRM;
    CALL RETAIL_DEMO_DB.OPS.SP_LOG(:P_RUN_ID, 'CLEAN_MERGE', 'FAILED', 0, :err);
    RAISE;
END;
$$;

-- ---------------------------------------------------------------- 4. curated daily sales (rolling 30 day rebuild)
CREATE OR REPLACE PROCEDURE RETAIL_DEMO_DB.OPS.SP_DAILY_SALES(P_RUN_ID VARCHAR)
  RETURNS VARCHAR
  LANGUAGE SQL
  EXECUTE AS OWNER
AS
$$
DECLARE
  n_rows NUMBER DEFAULT 0;
  err    VARCHAR;
BEGIN
  START TRANSACTION;
  DELETE FROM RETAIL_DEMO_DB.CURATED.DAILY_SALES WHERE ORDER_DATE >= DATEADD('day', -30, CURRENT_DATE());
  INSERT INTO RETAIL_DEMO_DB.CURATED.DAILY_SALES (ORDER_DATE, COUNTRY, CATEGORY, ORDERS, UNITS, REVENUE)
    SELECT ORDER_DATE, COUNTRY, CATEGORY,
           COUNT_IF(STATUS <> 'CANCELLED'),
           SUM(IFF(STATUS <> 'CANCELLED', QUANTITY, 0)),
           SUM(IFF(STATUS IN ('COMPLETED', 'SHIPPED'), AMOUNT, 0))
    FROM RETAIL_DEMO_DB.STAGING.ORDERS_CLEAN
    WHERE ORDER_DATE >= DATEADD('day', -30, CURRENT_DATE())
    GROUP BY ORDER_DATE, COUNTRY, CATEGORY;
  n_rows := SQLROWCOUNT;
  COMMIT;

  CALL RETAIL_DEMO_DB.OPS.SP_LOG(:P_RUN_ID, 'DAILY_SALES', 'OK', :n_rows, 'rows rebuilt in CURATED.DAILY_SALES');
  RETURN 'rebuilt ' || n_rows;
EXCEPTION
  WHEN OTHER THEN
    err := SQLERRM;
    ROLLBACK;
    CALL RETAIL_DEMO_DB.OPS.SP_LOG(:P_RUN_ID, 'DAILY_SALES', 'FAILED', 0, :err);
    RAISE;
END;
$$;

-- ---------------------------------------------------------------- 5. data-quality checks
-- Failed checks are recorded and logged as WARN. They do not stop the task graph:
-- that is deliberate, so the incident can pass unnoticed until somebody looks at the numbers.
CREATE OR REPLACE PROCEDURE RETAIL_DEMO_DB.OPS.SP_DQ_CHECK(P_RUN_ID VARCHAR)
  RETURNS VARCHAR
  LANGUAGE SQL
  EXECUTE AS OWNER
AS
$$
DECLARE
  n_fail NUMBER DEFAULT 0;
  n_all  NUMBER DEFAULT 0;
  st     VARCHAR;
  msg    VARCHAR;
  err    VARCHAR;
BEGIN
  INSERT INTO RETAIL_DEMO_DB.OPS.DQ_RESULTS (RUN_ID, CHECK_NAME, STATUS, OBSERVED, EXPECTED, DETAIL)
    SELECT :P_RUN_ID, 'NO_DUPLICATE_ORDER_IDS', IFF(c = 0, 'PASS', 'FAIL'), c::VARCHAR, '0',
           'rows minus distinct order_ids in STAGING.ORDERS_CLEAN'
    FROM (SELECT COUNT(*) - COUNT(DISTINCT ORDER_ID) AS c FROM RETAIL_DEMO_DB.STAGING.ORDERS_CLEAN);

  INSERT INTO RETAIL_DEMO_DB.OPS.DQ_RESULTS (RUN_ID, CHECK_NAME, STATUS, OBSERVED, EXPECTED, DETAIL)
    SELECT :P_RUN_ID, 'RAW_TO_STAGING_RECONCILIATION', IFF(raw_orders = staged + rejected, 'PASS', 'FAIL'),
           (staged + rejected)::VARCHAR, raw_orders::VARCHAR,
           'distinct non-null raw order_ids vs staged + rejected orders'
    FROM (
      SELECT (SELECT COUNT(DISTINCT ORDER_ID) FROM RETAIL_DEMO_DB.RAW.ORDERS_RAW WHERE ORDER_ID IS NOT NULL) AS raw_orders,
             (SELECT COUNT(*) FROM RETAIL_DEMO_DB.STAGING.ORDERS_CLEAN) AS staged,
             (SELECT COUNT(DISTINCT ORDER_ID) FROM RETAIL_DEMO_DB.STAGING.ORDERS_REJECTED WHERE ORDER_ID IS NOT NULL) AS rejected
    );

  -- Is the newest day's average order value in line with the previous 7 days, per source system?
  INSERT INTO RETAIL_DEMO_DB.OPS.DQ_RESULTS (RUN_ID, CHECK_NAME, STATUS, OBSERVED, EXPECTED, DETAIL)
    WITH latest AS (SELECT MAX(ORDER_DATE) AS d FROM RETAIL_DEMO_DB.STAGING.ORDERS_CLEAN),
    by_src AS (
      SELECT c.SOURCE_SYSTEM, l.d,
             AVG(IFF(c.ORDER_DATE = l.d, c.AMOUNT, NULL)) AS latest_avg,
             AVG(IFF(c.ORDER_DATE < l.d AND c.ORDER_DATE >= DATEADD('day', -7, l.d), c.AMOUNT, NULL)) AS prior_avg
      FROM RETAIL_DEMO_DB.STAGING.ORDERS_CLEAN c CROSS JOIN latest l
      GROUP BY c.SOURCE_SYSTEM, l.d
    )
    SELECT :P_RUN_ID, 'AVG_ORDER_AMOUNT_VS_PRIOR_7_DAYS:' || SOURCE_SYSTEM,
           IFF(prior_avg IS NULL OR latest_avg / NULLIF(prior_avg, 0) BETWEEN 0.5 AND 2, 'PASS', 'FAIL'),
           ROUND(latest_avg / NULLIF(prior_avg, 0), 2)::VARCHAR,
           'ratio between 0.5 and 2.0',
           'order date ' || d::VARCHAR || ': average ' || ROUND(latest_avg, 2)::VARCHAR
             || ' vs ' || COALESCE(ROUND(prior_avg, 2)::VARCHAR, 'n/a') || ' over the prior 7 days'
    FROM by_src;

  INSERT INTO RETAIL_DEMO_DB.OPS.DQ_RESULTS (RUN_ID, CHECK_NAME, STATUS, OBSERVED, EXPECTED, DETAIL)
    SELECT :P_RUN_ID, 'CURATED_REVENUE_MATCHES_STAGING', IFF(ABS(s - c) < 0.01, 'PASS', 'FAIL'),
           c::VARCHAR, s::VARCHAR, 'last 30 days of revenue: CURATED.DAILY_SALES vs STAGING.ORDERS_CLEAN'
    FROM (
      SELECT (SELECT COALESCE(SUM(AMOUNT), 0) FROM RETAIL_DEMO_DB.STAGING.ORDERS_CLEAN
               WHERE STATUS IN ('COMPLETED', 'SHIPPED') AND ORDER_DATE >= DATEADD('day', -30, CURRENT_DATE())) AS s,
             (SELECT COALESCE(SUM(REVENUE), 0) FROM RETAIL_DEMO_DB.CURATED.DAILY_SALES
               WHERE ORDER_DATE >= DATEADD('day', -30, CURRENT_DATE())) AS c
    );

  SELECT COUNT_IF(STATUS = 'FAIL'), COUNT(*) INTO :n_fail, :n_all
    FROM RETAIL_DEMO_DB.OPS.DQ_RESULTS WHERE RUN_ID = :P_RUN_ID;

  st  := IFF(n_fail = 0, 'OK', 'WARN');
  msg := n_fail || ' of ' || n_all || ' checks failed';
  CALL RETAIL_DEMO_DB.OPS.SP_LOG(:P_RUN_ID, 'DQ_CHECK', :st, :n_fail, :msg);
  RETURN msg;
EXCEPTION
  WHEN OTHER THEN
    err := SQLERRM;
    CALL RETAIL_DEMO_DB.OPS.SP_LOG(:P_RUN_ID, 'DQ_CHECK', 'FAILED', 0, :err);
    RAISE;
END;
$$;
