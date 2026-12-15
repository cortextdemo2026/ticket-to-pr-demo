import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.scope_guard import (  # noqa: E402
    check_scope,
    created_and_dropped,
    is_key_named,
    key_suffix,
    key_token,
    normalize_scope_entry,
)

KEY = "DEMO-123"
TOS = "RETAIL_DEMO_DB.SANDBOX"
PROD = "RETAIL_DEMO_DB.STAGING"
SCOPE = ["RETAIL_DEMO_DB.STAGING.T1", "RETAIL_DEMO_DB.CURATED.T2"]


def rules(sql, scope=SCOPE):
    return [v.rule for v in check_scope(sql, KEY, scope)]


class NamingTests(unittest.TestCase):
    def test_key_token(self):
        self.assertEqual(key_token("demo-123"), "DEMO_123")

    def test_only_the_validation_suffix_with_the_ticket_key_counts(self):
        self.assertEqual(key_suffix(KEY), "_VALIDATION_DEMO_123")
        self.assertTrue(is_key_named(f"{TOS}.T1_VALIDATION_DEMO_123", KEY))
        self.assertTrue(is_key_named(f"{TOS}.KEYS_VALIDATION_DEMO_123", KEY))
        self.assertTrue(is_key_named(f"{TOS}.ORDERS_CLEAN_BKP_VALIDATION_DEMO_123", KEY))
        self.assertTrue(is_key_named(f'{TOS}."t1_validation_demo_123"', KEY))
        self.assertFalse(is_key_named(f"{TOS}.T1", KEY))
        self.assertFalse(is_key_named(f"{TOS}.DEMO_123_T1", KEY))                  # the old prefix style
        self.assertFalse(is_key_named(f"{TOS}.T1_DEMO_123", KEY))                  # key without _VALIDATION_
        self.assertFalse(is_key_named(f"{TOS}.T1_VALIDATION_DEMO_1234", KEY))      # another ticket
        self.assertFalse(is_key_named(f"{TOS}.T1_VALIDATION_XDEMO_123", KEY))
        self.assertFalse(is_key_named(f"{TOS}._VALIDATION_DEMO_123", KEY))         # needs a <NAME>

    def test_scope_entries_are_normalised_and_validated(self):
        self.assertEqual(normalize_scope_entry("retail_demo_db.staging.t1"), "STAGING.T1")
        self.assertEqual(normalize_scope_entry("STAGING.T1"), "STAGING.T1")
        with self.assertRaises(ValueError):
            normalize_scope_entry("T1")


class WriteTargetTests(unittest.TestCase):
    def test_key_named_targets_pass(self):
        sql = (
            f"CREATE OR REPLACE TABLE {TOS}.T1_VALIDATION_DEMO_123 CLONE {PROD}.T1;"
            f"INSERT INTO {TOS}.T1_VALIDATION_DEMO_123 SELECT * FROM {TOS}.OTHER;"
            f"MERGE INTO {TOS}.T1_VALIDATION_DEMO_123 t USING {TOS}.S_VALIDATION_DEMO_123 s ON t.k = s.k WHEN MATCHED THEN UPDATE SET t.v = s.v;"
            f"DROP TABLE IF EXISTS {TOS}.T1_VALIDATION_DEMO_123;"
        )
        self.assertEqual(rules(sql), [])

    def test_a_shared_object_cannot_be_written_in_any_way(self):
        for sql in (
            f"CREATE OR REPLACE TABLE {TOS}.T1 AS SELECT 1;",
            f"INSERT INTO {TOS}.T1 VALUES (1);",
            f"UPDATE {TOS}.T1 SET a = 1 WHERE b = 2;",
            f"DELETE FROM {TOS}.T1 WHERE a = 1;",
            f"TRUNCATE TABLE {TOS}.T1;",
            f"DROP TABLE {TOS}.T1;",
            f"ALTER TABLE {TOS}.T1 ADD COLUMN c INT;",
            f"CALL {TOS}.SOME_SHARED_PROC();",
            f"CREATE OR REPLACE PROCEDURE {TOS}.P1() RETURNS STRING LANGUAGE SQL AS $$ SELECT 1 $$;",
            f"COMMENT ON TABLE {TOS}.T1 IS 'x';",
        ):
            self.assertIn("scope-write", rules(sql), sql)

    def test_schemas_are_never_created_or_dropped(self):
        self.assertIn("scope-schema", rules("CREATE SCHEMA RETAIL_DEMO_DB.SANDBOX;"))
        self.assertIn("scope-schema", rules("DROP SCHEMA RETAIL_DEMO_DB.SANDBOX;"))

    def test_calling_a_key_named_procedure_is_fine(self):
        self.assertEqual(rules(f"CALL {TOS}.P1_VALIDATION_DEMO_123();"), [])


class GrantTests(unittest.TestCase):
    def test_grant_on_a_key_named_object_only(self):
        ok = f"GRANT SELECT ON TABLE {TOS}.T1_VALIDATION_DEMO_123 TO ROLE DEMO_ETL_ROLE;"
        self.assertEqual(rules(ok), [])
        self.assertIn("scope-grant", rules(f"GRANT SELECT ON TABLE {TOS}.T1 TO ROLE DEMO_ETL_ROLE;"))

    def test_all_and_future_grants_are_refused(self):
        self.assertIn("scope-grant", rules(f"GRANT SELECT ON ALL TABLES IN SCHEMA {TOS} TO ROLE R;"))
        self.assertIn("scope-grant", rules(f"GRANT SELECT ON FUTURE TABLES IN SCHEMA {TOS} TO ROLE R;"))

    def test_procedure_grant_with_arguments(self):
        sql = f"GRANT USAGE ON PROCEDURE {TOS}.P1_VALIDATION_DEMO_123(VARCHAR, NUMBER) TO ROLE DEMO_ETL_ROLE;"
        self.assertEqual(rules(sql), [])


class ReadScopeTests(unittest.TestCase):
    def test_reads_inside_the_scope_pass(self):
        sql = f"SELECT * FROM {PROD}.T1 a JOIN RETAIL_DEMO_DB.CURATED.T2 b ON a.k = b.k WHERE a.d >= '2026-12-01';"
        self.assertEqual(rules(sql), [])

    def test_reads_outside_the_scope_are_refused(self):
        found = check_scope(f"SELECT * FROM {PROD}.SECRET_TABLE WHERE a = 1;", KEY, SCOPE)
        self.assertEqual([v.rule for v in found], ["scope-read"])
        self.assertIn("STAGING.SECRET_TABLE", found[0].detail)

    def test_empty_scope_allows_no_prod_table_reads(self):
        self.assertIn("scope-read", rules(f"SELECT * FROM {PROD}.T1 WHERE a = 1;", scope=[]))

    def test_clone_source_and_ctas_source_must_be_in_scope(self):
        self.assertIn("scope-read", rules(f"CREATE TABLE {TOS}.X_VALIDATION_DEMO_123 CLONE {PROD}.NOT_IN_SCOPE;"))
        self.assertIn("scope-read", rules(f"CREATE TABLE {TOS}.X_VALIDATION_DEMO_123 AS SELECT * FROM {PROD}.NOT_IN_SCOPE WHERE a = 1;"))

    def test_a_prod_name_inside_a_deployed_procedure_body_counts(self):
        sql = (f"CREATE OR REPLACE PROCEDURE {TOS}.P_VALIDATION_DEMO_123() RETURNS STRING LANGUAGE SQL AS $$ "
               f"BEGIN INSERT INTO {TOS}.T_VALIDATION_DEMO_123 SELECT * FROM STAGING.UNLISTED; RETURN 'ok'; END; $$;")
        self.assertIn("scope-read", rules(sql))

    def test_metadata_statements_are_exempt(self):
        for sql in (f"SHOW TABLES IN SCHEMA {PROD};", f"DESC TABLE {PROD}.ANYTHING;", f"EXPLAIN SELECT * FROM {PROD}.T1 WHERE a = 1;",
                    "SELECT GET_DDL('TABLE', 'RETAIL_DEMO_DB.STAGING.ANYTHING');",
                    "SELECT * FROM RETAIL_DEMO_DB.INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = 'STAGING';"):
            self.assertEqual(rules(sql), [], sql)

    def test_strings_comments_and_other_schemas_are_not_references(self):
        self.assertEqual(rules(f"SELECT 'STAGING.X' AS a FROM {TOS}.OTHER;"), [])
        self.assertEqual(rules(f"-- {PROD}.X\nSELECT 1 FROM {TOS}.OTHER;"), [])

    def test_quoted_and_lowercase_references_are_matched(self):
        self.assertIn("scope-read", rules('SELECT * FROM retail_demo_db.staging."LOWER_T" WHERE a = 1;'))
        self.assertEqual(rules('SELECT * FROM retail_demo_db."STAGING".t1 WHERE a = 1;'), [])



class CreatedAndDroppedTests(unittest.TestCase):
    def test_tables_and_views(self):
        created, dropped = created_and_dropped(f"CREATE OR REPLACE TRANSIENT TABLE {TOS}.T_VALIDATION_DEMO_123 AS SELECT 1")
        self.assertEqual((created, dropped), ([f"TABLE {TOS}.T_VALIDATION_DEMO_123"], []))
        created, dropped = created_and_dropped(f"DROP VIEW IF EXISTS {TOS}.V_VALIDATION_DEMO_123")
        self.assertEqual((created, dropped), ([], [f"VIEW {TOS}.V_VALIDATION_DEMO_123"]))

    def test_procedure_keeps_the_signature_needed_to_drop_it(self):
        created, _ = created_and_dropped(f"CREATE OR REPLACE PROCEDURE {TOS}.P_VALIDATION_DEMO_123(a VARCHAR, b NUMBER(38,0), c DEFAULT_T) RETURNS STRING LANGUAGE SQL AS $$ SELECT 1 $$")
        self.assertEqual(created, [f"PROCEDURE {TOS}.P_VALIDATION_DEMO_123(VARCHAR, NUMBER(38,0), DEFAULT_T)"])
        created, _ = created_and_dropped(f"CREATE PROCEDURE {TOS}.P2_VALIDATION_DEMO_123() RETURNS STRING LANGUAGE SQL AS $$ SELECT 1 $$")
        self.assertEqual(created, [f"PROCEDURE {TOS}.P2_VALIDATION_DEMO_123()"])
        _, dropped = created_and_dropped(f"DROP PROCEDURE IF EXISTS {TOS}.P_VALIDATION_DEMO_123(VARCHAR, NUMBER)")
        self.assertEqual(dropped, [f"PROCEDURE {TOS}.P_VALIDATION_DEMO_123(VARCHAR, NUMBER)"])

    def test_schemas_and_account_objects_are_never_listed(self):
        self.assertEqual(created_and_dropped("CREATE SCHEMA RETAIL_DEMO_DB.X"), ([], []))
        self.assertEqual(created_and_dropped("CREATE ROLE X"), ([], []))


if __name__ == "__main__":
    unittest.main()
