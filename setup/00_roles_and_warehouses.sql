-- 00  Roles, credit cap. Run once as ACCOUNTADMIN on a NEW trial account.
-- Everything in this demo is created fresh by these scripts and removed by 99_teardown.sql.

USE ROLE ACCOUNTADMIN;
-- Quoted on purpose: a user created with a lower case name is only found when its name is in double quotes.
SET demo_user = '"' || CURRENT_USER() || '"';

-- Four roles with four different jobs.
CREATE ROLE IF NOT EXISTS DEMO_ADMIN        COMMENT = 'Owns the demo database and warehouses. Setup only.';
CREATE ROLE IF NOT EXISTS DEMO_ETL_ROLE     COMMENT = 'Owns and runs the data pipeline and its tasks.';
CREATE ROLE IF NOT EXISTS DEMO_AGENT_ROLE   COMMENT = 'Used by the ticket automation: read-only on the pipeline layers, full control of SANDBOX only.';
CREATE ROLE IF NOT EXISTS DEMO_ANALYST_ROLE COMMENT = 'Business users of the Cortex Agent: read access to curated data and operations logs.';

GRANT CREATE DATABASE  ON ACCOUNT TO ROLE DEMO_ADMIN;
GRANT CREATE WAREHOUSE ON ACCOUNT TO ROLE DEMO_ADMIN;
GRANT EXECUTE TASK     ON ACCOUNT TO ROLE DEMO_ETL_ROLE;

-- Role hierarchy: the admin can see everything the others own. The agent role stays separate.
GRANT ROLE DEMO_ETL_ROLE     TO ROLE DEMO_ADMIN;
GRANT ROLE DEMO_ANALYST_ROLE TO ROLE DEMO_ADMIN;
GRANT ROLE DEMO_ADMIN        TO ROLE SYSADMIN;

-- Your own user gets every demo role so you can switch between them on stage.
GRANT ROLE DEMO_ADMIN        TO USER IDENTIFIER($demo_user);
GRANT ROLE DEMO_ETL_ROLE     TO USER IDENTIFIER($demo_user);
GRANT ROLE DEMO_AGENT_ROLE   TO USER IDENTIFIER($demo_user);
GRANT ROLE DEMO_ANALYST_ROLE TO USER IDENTIFIER($demo_user);

-- AI access. The agent role is the one Cortex Code runs as, so it needs the agent role as well as inference access.
GRANT DATABASE ROLE SNOWFLAKE.CORTEX_USER          TO ROLE DEMO_AGENT_ROLE;
GRANT DATABASE ROLE SNOWFLAKE.CORTEX_AGENT_USER    TO ROLE DEMO_AGENT_ROLE;
GRANT DATABASE ROLE SNOWFLAKE.CORTEX_AGENT_USER    TO ROLE DEMO_ANALYST_ROLE;
GRANT DATABASE ROLE SNOWFLAKE.CORTEX_ANALYST_USER  TO ROLE DEMO_ANALYST_ROLE;

-- Credit cap for the whole demo (trial accounts have a fixed credit balance).
CREATE RESOURCE MONITOR IF NOT EXISTS DEMO_RM
  WITH CREDIT_QUOTA = 20
  TRIGGERS ON 80 PERCENT DO NOTIFY
           ON 100 PERCENT DO SUSPEND;

SHOW ROLES LIKE 'DEMO_%';
