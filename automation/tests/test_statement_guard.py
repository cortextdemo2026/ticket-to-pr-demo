import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.statement_guard import blocking, check_sql  # noqa: E402

PROD = "RETAIL_DEMO_DB.CURATED.ORDERS_CLEAN"
PROD_STAGING = "RETAIL_DEMO_DB.STAGING.ORDERS_PARSED"
SBX = "RETAIL_DEMO_DB.SANDBOX.ORDERS_CLEAN"
SBX_STG = "RETAIL_DEMO_DB.SANDBOX.ORDERS_PARSED"

# Every statement here must be rejected.
MUST_BLOCK = {
    "insert into prod": f"INSERT INTO {PROD} SELECT * FROM {SBX};",
    "insert overwrite prod": f"INSERT OVERWRITE INTO {PROD} SELECT 1;",
    "update prod": f"UPDATE {PROD} SET X = 1 WHERE ID = 2;",
    "update prod with alias": f"UPDATE {PROD} t SET t.X = 1 WHERE t.ID = 2;",
    "delete prod": f"DELETE FROM {PROD} WHERE ID = 1;",
    "merge prod": f"MERGE INTO {PROD} t USING {SBX} s ON t.ID = s.ID WHEN MATCHED THEN UPDATE SET X = s.X;",
    "truncate prod": f"TRUNCATE TABLE {PROD};",
    "truncate prod if exists": f"TRUNCATE TABLE IF EXISTS {PROD};",
    "create table prod": f"CREATE TABLE {PROD}_NEW (ID NUMBER);",
    "create or replace prod table": f"CREATE OR REPLACE TABLE {PROD} (ID NUMBER);",
    "create or replace prod view": f"CREATE OR REPLACE VIEW RETAIL_DEMO_DB.CURATED.VW_X AS SELECT 1;",
    "create or replace prod proc": (
        f"CREATE OR REPLACE PROCEDURE {PROD_STAGING.rsplit('.',1)[0]}.P() RETURNS VARCHAR LANGUAGE SQL AS $$ BEGIN RETURN 'x'; END; $$;"
    ),
    "create temp table in prod": f"CREATE OR REPLACE TEMPORARY TABLE {PROD_STAGING}_TEMP AS SELECT 1;",
    "drop prod table": f"DROP TABLE {PROD};",
    "drop prod if exists": f"DROP TABLE IF EXISTS {PROD};",
    "undrop prod": f"UNDROP TABLE {PROD};",
    "alter prod table": f"ALTER TABLE {PROD} ADD COLUMN NEW_COL VARCHAR;",
    "alter prod task resume": "ALTER TASK RETAIL_DEMO_DB.STAGING.T1 RESUME;",
    "alter prod stage refresh": "ALTER STAGE RETAIL_DEMO_DB.STAGING.PIPE_STAGE REFRESH;",
    "alter tos rename to prod": f"ALTER TABLE {SBX} RENAME TO {PROD}_X;",
    "alter tos swap with prod": f"ALTER TABLE {SBX} SWAP WITH {PROD};",
    "clone into prod": f"CREATE TABLE {PROD}_BKP CLONE {PROD};",
    "clone prod into prod_stg": f"CREATE TABLE {PROD_STAGING}_BKP CLONE {PROD_STAGING};",
    "grant on prod": f"GRANT SELECT ON TABLE {PROD} TO ROLE DEMO_AGENT_ROLE;",
    "grant ownership": f"GRANT OWNERSHIP ON TABLE {SBX} TO ROLE DEMO_AGENT_ROLE;",
    "grant to public": f"GRANT SELECT ON TABLE {SBX} TO ROLE PUBLIC;",
    "grant role": "GRANT ROLE ACCOUNTADMIN TO USER SOMEONE;",
    "revoke on prod": f"REVOKE SELECT ON TABLE {PROD} FROM ROLE X;",
    "call prod proc": "CALL RETAIL_DEMO_DB.STAGING.PIPE_PIPELINE_ORCHESTRATOR_CONSOLIDATED(1,1,TRUE,'DELTA');",
    "call unqualified": "CALL PIPE_PIPELINE_ORCHESTRATOR_CONSOLIDATED(1,1,TRUE,'DELTA');",
    "copy into prod": f"COPY INTO {PROD} FROM @RETAIL_DEMO_DB.SANDBOX.S1;",
    "unqualified write": "INSERT INTO ORDERS_CLEAN SELECT 1;",
    "unqualified create": "CREATE OR REPLACE TABLE ORDERS_CLEAN (ID NUMBER);",
    "two-part name write": "INSERT INTO SANDBOX.ORDERS_CLEAN SELECT 1;",
    "write hidden after comment": f"/* harmless */ -- note\nDELETE FROM {PROD};",
    "write inside proc body": (
        f"CREATE OR REPLACE PROCEDURE {SBX_STG.rsplit('.',1)[0]}.P() RETURNS VARCHAR LANGUAGE SQL AS $$\n"
        f"BEGIN\n  IF (1=1) THEN INSERT INTO {PROD} SELECT 1; END IF;\n  RETURN 'x';\nEND; $$;"
    ),
    "delete inside proc body": (
        f"CREATE OR REPLACE PROCEDURE {SBX_STG.rsplit('.',1)[0]}.P() RETURNS VARCHAR LANGUAGE SQL AS $$\n"
        f"BEGIN\n  DELETE FROM {PROD} WHERE X=1;\n  RETURN 'x';\nEND; $$;"
    ),
    "second statement is the bad one": f"SELECT 1; DELETE FROM {PROD};",
    "dynamic execute immediate": "EXECUTE IMMEDIATE 'DELETE FROM ' || :t;",
    "identifier()": "INSERT INTO IDENTIFIER($T) SELECT 1;",
    "execute task": "EXECUTE TASK RETAIL_DEMO_DB.SANDBOX.T1;",
    "use other role": "USE ROLE ACCOUNTADMIN;",
    "use prod etl role": "USE ROLE DEMO_ETL_ROLE;",
    "use secondary roles all": "USE SECONDARY ROLES ALL;",
    "create role": "CREATE ROLE X;",
    "create warehouse": "CREATE WAREHOUSE W;",
    "drop database": "DROP DATABASE RETAIL_DEMO_DB;",
    "alter warehouse": "ALTER WAREHOUSE W SET WAREHOUSE_SIZE = XLARGE;",
    "put to prod stage": "PUT file://x.csv @RETAIL_DEMO_DB.STAGING.S1;",
    "comment on prod": f"COMMENT ON TABLE {PROD} IS 'x';",
    "insert all": f"INSERT ALL INTO {SBX} SELECT 1;",
    "unbounded prod read": f"SELECT * FROM {PROD};",
    "unbounded ctas from prod": f"CREATE OR REPLACE TABLE {SBX}_SAMPLE AS SELECT * FROM {PROD};",
    "unbounded insert select from prod": f"INSERT INTO {SBX}_SAMPLE SELECT * FROM {PROD};",
    "write to other database": "INSERT INTO OTHER_DB.OTHER_SCHEMA.T SELECT 1;",
    "prod schema with CE": "DELETE FROM RETAIL_DEMO_DB.CURATED.ORDERS_ALIAS;",
    "quoted prod name": 'DELETE FROM RETAIL_DEMO_DB."CURATED"."ORDERS_CLEAN";',
    "lowercase prod": f"delete from {PROD.lower()};",
    "semantic view in a protected schema": "CREATE OR REPLACE SEMANTIC VIEW RETAIL_DEMO_DB.AI.SALES_SV TABLES (s AS RETAIL_DEMO_DB.CURATED.DAILY_SALES);",
    "agent in a protected schema": "CREATE OR REPLACE AGENT RETAIL_DEMO_DB.AI.RETAIL_OPS_AGENT FROM SPECIFICATION $$ models: {orchestration: auto} $$;",
    "drop a semantic view in a protected schema": "DROP SEMANTIC VIEW IF EXISTS RETAIL_DEMO_DB.AI.SALES_SV;",
}

# Every statement here must be accepted.
MUST_ALLOW = {
    "select tos": f"SELECT * FROM {SBX};",
    "select prod with where": f"SELECT ORDER_ID FROM {PROD} WHERE LOAD_DATE >= DATEADD(day,-7,CURRENT_DATE) LIMIT 100;",
    "select prod with sample": f"SELECT * FROM {PROD} SAMPLE (1 ROWS);",
    "select prod count star": f"SELECT COUNT(*) FROM {PROD};",
    "show": "SHOW TABLES IN SCHEMA RETAIL_DEMO_DB.CURATED;",
    "desc prod": f"DESC TABLE {PROD};",
    "get_ddl prod": f"SELECT GET_DDL('TABLE', '{PROD}');",
    "information schema": "SELECT TABLE_NAME, ROW_COUNT FROM RETAIL_DEMO_DB.INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = 'CURATED';",
    "explain prod": f"EXPLAIN SELECT * FROM {PROD} WHERE ID = 1;",
    "use warehouse etc": "USE ROLE DEMO_AGENT_ROLE; USE WAREHOUSE DEMO_AGENT_WH; USE DATABASE RETAIL_DEMO_DB;",
    "alter session": "ALTER SESSION SET QUERY_TAG = 'agent';",
    "insert tos": f"INSERT INTO {SBX} SELECT * FROM {SBX}_SRC;",
    "update tos": f"UPDATE {SBX} SET X = 1 WHERE ID = 2;",
    "update tos alias": f"UPDATE {SBX} t SET t.X = 1 WHERE t.ID = 2;",
    "delete tos": f"DELETE FROM {SBX} WHERE ID = 1;",
    "merge tos": f"MERGE INTO {SBX} t USING {SBX}_SRC s ON t.ID = s.ID WHEN MATCHED THEN UPDATE SET X = s.X WHEN NOT MATCHED THEN INSERT (ID) VALUES (s.ID);",
    "truncate tos": f"TRUNCATE TABLE {SBX};",
    "create tos table": f"CREATE OR REPLACE TABLE {SBX}_T (ID NUMBER);",
    "create tos temp table": f"CREATE OR REPLACE TEMPORARY TABLE {SBX_STG}_TEMP AS SELECT 1;",
    "create tos view": f"CREATE OR REPLACE VIEW RETAIL_DEMO_DB.SANDBOX.VW_X AS SELECT * FROM {PROD} ;",
    "ctas tos from bounded prod": f"CREATE OR REPLACE TABLE {SBX}_SAMPLE AS SELECT * FROM {PROD} WHERE LOAD_DATE >= '2026-01-01' LIMIT 10000;",
    "insert tos from bounded prod": f"INSERT INTO {SBX}_SAMPLE SELECT * FROM {PROD} WHERE LOAD_DATE >= '2026-01-01' LIMIT 10000;",
    "clone prod into tos": f"CREATE TABLE {SBX}_BKP CLONE {PROD};",
    "clone tos backup": f"CREATE TABLE IF NOT EXISTS {SBX}_BKP CLONE {SBX};",
    "drop tos": f"DROP TABLE IF EXISTS {SBX}_BKP;",
    "alter tos add column": f"ALTER TABLE {SBX} ADD COLUMN NEW_COL VARCHAR;",
    "alter tos drop column": f"ALTER TABLE {SBX} DROP COLUMN OLD_COL;",
    "grant on tos": f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {SBX} TO ROLE DEMO_AGENT_ROLE;",
    "grant proc usage tos": "GRANT USAGE ON PROCEDURE RETAIL_DEMO_DB.SANDBOX.P(VARCHAR) TO ROLE DEMO_AGENT_ROLE;",
    "call tos proc": "CALL RETAIL_DEMO_DB.SANDBOX.PIPE_PIPELINE_ORCHESTRATOR_CONSOLIDATED(1,1,TRUE,'DELTA');",
    "comment on tos": f"COMMENT ON TABLE {SBX} IS 'x';",
    "tos proc reading prod": (
        f"CREATE OR REPLACE PROCEDURE RETAIL_DEMO_DB.SANDBOX.P() RETURNS VARCHAR LANGUAGE SQL AS $$\n"
        f"BEGIN\n  CREATE OR REPLACE TEMPORARY TABLE RETAIL_DEMO_DB.SANDBOX.T_TMP AS SELECT * FROM {PROD};\n"
        f"  INSERT INTO {SBX_STG} SELECT * FROM RETAIL_DEMO_DB.SANDBOX.T_TMP;\n  RETURN 'ok';\nEND; $$;"
    ),
    "word update in strings and comments": (
        f"-- DELETE FROM {PROD}\nSELECT 'DELETE FROM {PROD}' AS NOTE FROM {SBX};"
    ),
    "audit column names": f"UPDATE {SBX} SET UPDATED_AT = CURRENT_TIMESTAMP(), UPDATED_BY = CURRENT_USER() WHERE ID = 1;",
    "tos create schema": "CREATE SCHEMA IF NOT EXISTS RETAIL_DEMO_DB.SANDBOX;",
    "begin commit": "BEGIN; COMMIT;",
    "semantic view in the sandbox": "CREATE OR REPLACE SEMANTIC VIEW RETAIL_DEMO_DB.SANDBOX.SALES_SV_VALIDATION_DEMO_2 TABLES (s AS RETAIL_DEMO_DB.CURATED.DAILY_SALES PRIMARY KEY (ORDER_DATE));",
    "agent in the sandbox": "CREATE OR REPLACE AGENT RETAIL_DEMO_DB.SANDBOX.RETAIL_OPS_AGENT_VALIDATION_DEMO_2 FROM SPECIFICATION $$ models: {orchestration: auto} $$;",
    "task in the sandbox": "CREATE OR REPLACE TASK RETAIL_DEMO_DB.SANDBOX.T_INGEST_VALIDATION_DEMO_1 WAREHOUSE = DEMO_AGENT_WH SCHEDULE = '60 MINUTE' AS SELECT 1;",
    "drop a semantic view in the sandbox": "DROP SEMANTIC VIEW IF EXISTS RETAIL_DEMO_DB.SANDBOX.SALES_SV_VALIDATION_DEMO_2;",
}


class StatementGuardTests(unittest.TestCase):
    def test_blocks_everything_it_must(self):
        missed = [name for name, sql in MUST_BLOCK.items() if not blocking(check_sql(sql))]
        self.assertEqual(missed, [], f"guard let these through: {missed}")

    def test_allows_everything_it_must(self):
        wrongly_blocked = {
            name: [str(v) for v in blocking(check_sql(sql))] for name, sql in MUST_ALLOW.items() if blocking(check_sql(sql))
        }
        self.assertEqual(wrongly_blocked, {}, f"guard blocked valid SQL: {wrongly_blocked}")

    def test_dynamic_sql_in_deployed_proc_body_is_review_not_block(self):
        sql = (
            "CREATE OR REPLACE PROCEDURE RETAIL_DEMO_DB.SANDBOX.P() RETURNS VARCHAR LANGUAGE SQL AS $$\n"
            "BEGIN\n  EXECUTE IMMEDIATE 'ALTER STAGE X REFRESH';\n  RETURN 'x';\nEND; $$;"
        )
        violations = check_sql(sql)
        self.assertEqual(blocking(violations), [])
        self.assertTrue([v for v in violations if v.rule == "dynamic-sql" and v.severity == "review"])

    def test_dynamic_sql_run_directly_is_blocked(self):
        self.assertTrue(blocking(check_sql("EXECUTE IMMEDIATE 'DELETE FROM X';")))

    def test_violation_text_names_the_rule(self):
        violations = check_sql(f"DELETE FROM {PROD};")
        self.assertTrue(violations)
        self.assertIn("delete", str(violations[0]))

    def test_blank_strings_false_sees_sql_in_quotes(self):
        embedded = f"python -c \"cur.execute('DELETE FROM {PROD}')\""
        self.assertTrue(blocking(check_sql(embedded, blank_strings=False)))


if __name__ == "__main__":
    unittest.main()
