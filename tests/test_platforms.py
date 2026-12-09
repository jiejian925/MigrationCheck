import base64
import io
import re
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from openpyxl import load_workbook

from migration_check.inputs import PLATFORM_TABLES, PLATFORMS, database_input, statement
from migration_check.server import create_app


class PlatformVerification(unittest.TestCase):
    def test_offline_matrix_executes_every_direction_without_network_clients(self):
        client = create_app().test_client()
        nonce = re.search(r'name="migration-nonce" content="([^"]+)"', client.get("/").text).group(1)
        with (
            patch("google.cloud.bigquery.Client", side_effect=AssertionError("Live client is forbidden")),
            patch("pyodbc.connect", side_effect=AssertionError("Live ODBC is forbidden")),
        ):
            response = client.post("/offline", headers={"X-Migration-Nonce": nonce})
        self.assertEqual(response.status_code, 200)
        payload = response.json
        self.assertEqual(payload["status"], "Offline platform checks passed", payload["details"])
        self.assertEqual(payload["scenario_count"], 270)
        self.assertEqual(len(payload["checks"]), 30)
        self.assertEqual(len({check[0] for check in payload["checks"]}), 30)
        self.assertTrue(all(row[1:4] == [9, 9, True] for row in payload["checks"]))
        with io.BytesIO(base64.b64decode(payload["report"])) as stream:
            workbook = load_workbook(stream, read_only=True)
            self.assertIn("Platform SQL", workbook.sheetnames)
            self.assertEqual(len(list(workbook["Checks"].values)), 271)
            self.assertEqual(len(list(workbook["Platform SQL"].values)), 61)
            workbook.close()
        self.assertEqual(client.post("/offline").status_code, 403)

    def test_all_odbc_platforms_send_generated_queries_to_the_driver(self):
        for platform in PLATFORMS.keys() - {"bigquery"}:
            with self.subTest(platform=platform), patch("pyodbc.connect") as connector:
                database = connector.return_value
                cursor = database.cursor.return_value
                cursor.description = [("id",)]
                cursor.fetchmany.side_effect = [[(1,), (2,)], []]
                config = {"mode": "ref", "target_platform": platform,
                          "target_table": PLATFORM_TABLES[platform], "target_connection": "Fixture"}
                with database_input(config, "target", auth={"user": "fixture", "password": "mock-only"}) as data:
                    self.assertEqual(data.columns, ["id"])
                    self.assertEqual(list(data.rows), [(1,), (2,)])
                cursor.execute.assert_called_once_with(statement(config, "target"))
                self.assertEqual(database.timeout, 600)
                cursor.close.assert_called_once()
                database.close.assert_called_once()

    def test_bigquery_uses_configured_job_location_without_live_sign_in(self):
        with patch("google.cloud.bigquery.Client") as factory:
            api = factory.return_value.__enter__.return_value
            job = api.query.return_value
            rows = MagicMock()
            rows.schema = [SimpleNamespace(name="id")]
            rows.__iter__.return_value = iter([(1,)])
            job.result.return_value = rows
            config = {"mode": "ref", "source_platform": "bigquery", "source_connection": "local-fixture",
                      "source_table": PLATFORM_TABLES["bigquery"], "source_bq_location": "europe-west2"}
            with database_input(config, "source") as data:
                self.assertEqual(list(data.rows), [(1,)])
            self.assertEqual(api.query.call_args.kwargs["location"], "europe-west2")
            self.assertEqual(api.query.call_args.kwargs["job_config"].maximum_bytes_billed, 1073741824)


if __name__ == "__main__":
    unittest.main()
