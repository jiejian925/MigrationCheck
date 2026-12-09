import base64
import io
import json
import re
import unittest
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import patch

from openpyxl import Workbook, load_workbook

from migration_check.core import ValidationError, canonical, compare
from migration_check.inputs import Input, database_input, read_query, statement
from migration_check.rule_draft import validate_draft
from migration_check.server import create_app


class CanonicalizationTest(unittest.TestCase):
    def test_default_and_strict(self):
        self.assertEqual(canonical(" ACME ", {}), canonical("acme", {}))
        self.assertNotEqual(canonical(" ACME ", {"strict": True}), canonical("acme", {}))
        self.assertEqual(canonical(datetime(2026, 1, 1, microsecond=1), {}),
                         canonical(datetime(2026, 1, 1, microsecond=2), {}))
        self.assertNotEqual(canonical(datetime(2026, 1, 1, microsecond=1), {}, True),
                            canonical(datetime(2026, 1, 1, microsecond=2), {}, True))

    def test_numeric_precision_and_null(self):
        number = Decimal("9007199254740993123456789012345678901")
        self.assertEqual(canonical(number, {}), canonical(int(number), {}))
        self.assertNotEqual(canonical(number, {}), canonical(int(number) + 1, {}))
        self.assertEqual(canonical(Decimal("5.00"), {}), canonical(5, {}))
        self.assertEqual(len({tuple(canonical(value, {})) for value in (None, "", "__NULL__")}), 3)

    def test_duplicate_rows_and_delimiter_collision(self):
        a = Input(["x", "y"], [("a||b", "c"), ("a", "b||c"), ("a", "b||c")])
        b = Input(["y", "x"], [("c", "a||b"), ("c", "a||b"), ("b||c", "a")])
        result = compare(a, b, {"mode": "sql"})
        self.assertEqual(result["status"], "Differences found")
        self.assertEqual(len(result["details"]), 2)

    def test_unique_key_and_partial(self):
        a = Input(["id", "amount"], [(1, 10), (2, 20)])
        b = Input(["id", "amount"], [(1, 20), (2, 10)])
        result = compare(a, b, {"mode": "sql", "key": "id"})
        self.assertEqual([row[1] for row in result["details"]], ["amount", "amount"])
        self.assertEqual(compare(a, b, {"mode": "file", "mapping": {"id": "id"}})["status"],
                         "Matched selected columns")
        with self.assertRaisesRegex(ValidationError, "not unique"):
            compare(Input(["id"], [(1,), (1,)]), b, {"mode": "sql", "key": "id", "mapping": {"id": "id"}})

    def test_timezone_requires_mapping(self):
        a = Input(["stamp"], [(datetime(2026, 1, 1),)])
        b = Input(["stamp"], [(datetime(2026, 1, 1, tzinfo=timezone.utc),)])
        with self.assertRaisesRegex(ValidationError, "Set a time zone"):
            compare(a, b, {"mode": "sql"})
        self.assertEqual(compare(a, b, {"mode": "sql", "source_zone": "UTC"})["status"], "Matched")

    def test_fact_keeps_exact_sum_and_null(self):
        a = Input(["measure", "dim"], [(None, "A")])
        b = Input(["measure", "dim"], [(0, "A")])
        self.assertEqual(compare(a, b, {"mode": "fact", "measures": "measure"})["status"], "Differences found")
        a.rows = [(Decimal("999999999999999999999999999.1234"), "A"), (Decimal(".0001"), "a")]
        b.rows = [(Decimal("999999999999999999999999999.1235"), "a"), (0, "A")]
        self.assertEqual(compare(a, b, {"mode": "fact", "measures": "measure"})["status"], "Matched")
        with self.assertRaisesRegex(ValidationError, "Row budget exceeded"):
            compare(a, b, {"mode": "ref", "max_rows": "1"})

    def test_draft_cases_must_agree_with_script(self):
        draft = {"rule": {"type": "integer"}, "cases": [
            {"source": "1.0", "target": 1, "match": True},
            {"source": "2", "target": 1, "match": False},
        ]}
        validate_draft(draft)
        draft["cases"][1]["match"] = True
        with self.assertRaises(ValidationError):
            validate_draft(draft)

    def test_date_windows_and_select_only(self):
        options = {"mode": "fact", "source_platform": "bigquery", "source_table": "project.data.table",
                   "source_date": "stamp", "start": "2026-01-31", "end": "2026-01-31"}
        self.assertIn("< CAST('2026-02-01' AS DATE)", statement(options, "source"))
        options["source_date_kind"] = "integer"
        self.assertIn("BETWEEN 20260131 AND 20260131", statement(options, "source"))
        self.assertEqual(read_query("WITH t AS (SELECT 1 AS n) SELECT n FROM t;")[-8:], "n FROM t")
        with self.assertRaises(ValidationError):
            read_query("SELECT 1; SELECT 2")


class InterfaceTest(unittest.TestCase):
    def setUp(self):
        self.client = create_app().test_client()
        nonce = re.search(r'name="migration-nonce" content="([^"]+)"', self.client.get("/").text).group(1)
        self.headers = {"X-Migration-Nonce": nonce}

    def test_demo_and_report(self):
        result = self.client.post("/compare", data={"mode": "file", "demo": "yes"}, headers=self.headers)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json["status"], "Differences found")
        book = load_workbook(io.BytesIO(base64.b64decode(result.json["report"])), read_only=True)
        self.assertEqual(book.sheetnames, ["Run summary", "Checks", "Differences", "Columns and rules"])
        self.assertEqual(self.client.post("/compare", data={"mode": "file"}).status_code, 403)

    def test_compare_csv_to_excel_with_type_rules(self):
        book = Workbook()
        book.active.append(["id", "amount"])
        book.active.append(["001", 5])
        excel = io.BytesIO()
        book.save(excel)
        excel.seek(0)
        result = self.client.post("/compare", data={"mode": "file",
            "source_file": (io.BytesIO(b"id,amount\n001,5.00\n"), "source.csv"),
            "target_file": (excel, "target.xlsx"), "rules": '{"amount":{"type":"decimal"}}'},
            headers=self.headers)
        self.assertEqual(result.status_code, 200, result.json)
        self.assertEqual(result.json["status"], "Matched")

    def test_ref_fact_and_sql_route_with_fixture_connectors(self):
        @contextmanager
        def connector(config, side):
            yield Input(["id", "amount"], [(1, Decimal("2.50")), (2, Decimal("3.50"))])

        data = {"source_platform": "teradata", "target_platform": "bigquery",
                "source_table": "dataset.source_table", "target_table": "project.dataset.target_table",
                "source_where": "amount > 0", "target_where": "amount > 0",
                "source_sql": "SELECT 1 AS id, 2 AS amount", "target_sql": "SELECT 1 AS id, 2 AS amount",
                "measures": "amount"}
        with patch("migration_check.server.database_input", connector):
            for mode in ("ref", "fact", "sql"):
                with self.subTest(mode=mode):
                    result = self.client.post("/compare", data={**data, "mode": mode}, headers=self.headers)
                    self.assertEqual(result.status_code, 200, result.json)
                    self.assertEqual(result.json["status"], "Matched")

    def test_connection_check_only_passes_the_selected_side(self):
        @contextmanager
        def connector(config, side, *, auth, query):
            self.assertEqual(side, "source")
            self.assertEqual(query, "SELECT 1")
            self.assertEqual(auth, {"user": "test-user", "password": "placeholder"})
            self.assertNotIn("source_password", config)
            yield Input(["test"], [(1,)])

        data = {"side": "source", "source_platform": "teradata", "source_connection": "QA",
                "source_authentication": "password", "source_user": "test-user",
                "source_password": "placeholder", "target_password": "unrelated"}
        with patch("migration_check.server.database_input", connector):
            result = self.client.post("/check-connection", data=data, headers=self.headers)
        self.assertEqual(result.status_code, 200)
        self.assertNotIn("placeholder", result.text)
        self.assertEqual(self.client.post("/check-connection", data=data).status_code, 403)

    def test_service_key_validation_and_config_isolation(self):
        key = {"type": "service_account", "project_id": "sample",
               "client_email": "fake@example.test", "private_key": "synthetic-key",
               "token_uri": "https://oauth2.googleapis.com/token"}
        @contextmanager
        def connector(config, side, *, auth, query):
            self.assertNotIn("source_service_account", config)
            self.assertEqual(auth["key"]["private_key"], "synthetic-key")
            yield Input(["test"], [(1,)])

        def test_key(data):
            return self.client.post("/check-connection", headers=self.headers, data={
                "side": "source", "source_platform": "bigquery", "source_authentication": "service-account",
                "source_service_account": (io.BytesIO(json.dumps(data).encode()), "key.json"),
            })

        with patch("migration_check.server.database_input", side_effect=connector) as wrapped:
            good = test_key(key)
            bad = test_key({**key, "token_uri": "https://example.test/collect"})
            self.assertEqual(wrapped.call_count, 1)
        self.assertEqual(good.status_code, 200)
        self.assertEqual(bad.status_code, 422)
        self.assertNotIn("synthetic-key", good.text + bad.text)

    def test_odbc_uses_only_escaped_sign_in_values(self):
        import pyodbc

        def target(connection_string, **options):
            self.assertEqual(connection_string, "DSN=QA;UID={a;b};PWD={pass}};word}")
            raise pyodbc.Error("28000", "fixture denied")

        with patch("pyodbc.connect", target), self.assertRaises(pyodbc.Error):
            with database_input({"source_platform": "teradata", "source_connection": "QA"},
                                "source", auth={"user": "a;b", "password": "pass};word"}, query="SELECT 1"):
                self.fail("The fixture rejects the connection.")


if __name__ == "__main__":
    unittest.main()
