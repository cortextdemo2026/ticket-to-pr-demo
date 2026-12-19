-- ETL/country/01_country.sql
-- Country list: a five-row, unrefreshed lookup table so reports can show a country name
-- ("Germany") next to the 2-letter code ("DE"). Run as DEMO_ETL_ROLE.

USE ROLE DEMO_ETL_ROLE;
USE WAREHOUSE DEMO_ETL_WH;
USE DATABASE RETAIL_DEMO_DB;

-- ---------------------------------------------------------------- CURATED: country lookup
CREATE TABLE IF NOT EXISTS RETAIL_DEMO_DB.CURATED.COUNTRY (
  COUNTRY_CODE VARCHAR NOT NULL,
  COUNTRY_NAME VARCHAR NOT NULL,
  CONSTRAINT PK_COUNTRY PRIMARY KEY (COUNTRY_CODE)
) COMMENT = 'One row per country code shown in reports. Loaded once by ETL/country/01_country.sql, not refreshed';

MERGE INTO RETAIL_DEMO_DB.CURATED.COUNTRY t
USING (
  SELECT 'US' AS COUNTRY_CODE, 'United States' AS COUNTRY_NAME UNION ALL
  SELECT 'CA', 'Canada' UNION ALL
  SELECT 'DE', 'Germany' UNION ALL
  SELECT 'FR', 'France' UNION ALL
  SELECT 'GB', 'United Kingdom'
) s
ON t.COUNTRY_CODE = s.COUNTRY_CODE
WHEN MATCHED THEN UPDATE SET t.COUNTRY_NAME = s.COUNTRY_NAME
WHEN NOT MATCHED THEN INSERT (COUNTRY_CODE, COUNTRY_NAME) VALUES (s.COUNTRY_CODE, s.COUNTRY_NAME);
