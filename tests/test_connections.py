import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from migration_check.connections import direct_options, odbc_connection, teradata_proxy
from migration_check.core import ValidationError
from migration_check.inputs import request_auth
from migration_check.server import configuration, create_app


def settings(platform, **fields):
    return {f"source_{name}": value for name, value in
            {"platform": platform, "connect_mode": "direct", "host": "server.example.com", **fields}.items()}


class VendorConnections(unittest.TestCase):
    def test_teradata_gateway_and_proxy_are_separate(self):
        config = settings("teradata", host="https://gateway.example.com", port="8443",
                          td_proxy="proxy.example.com:8080")
        options = direct_options(config, "source", "teradata",
                                 {"method": "ldap", "user": "qa", "password": "fixture"})
        self.assertEqual(options, {"DBCName": "gateway.example.com", "HTTPS_PORT": 8443,
                                  "SSLMode": "Verify-Full", "Authentication": "LDAP",
                                  "HTTPS_PROXY": "http://proxy.example.com:8080", "UID": "qa", "PWD": "fixture"})
        for invalid in ("https://proxy.example.com", "http://user:secret@proxy.example.com", "proxy.example.com/path", "proxy.example.com:0"):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                teradata_proxy(invalid)

    def test_redshift_uses_cluster_endpoint_and_verified_tls(self):
        config = settings("redshift", database="warehouse")
        connection = odbc_connection(config, "source", "redshift",
                                     {"method": "password", "user": "qa", "password": "f};ixture"},
                                     lambda: ["SQL Server", "Amazon Redshift ODBC Driver (x64)"])
        for entry in ("Server={server.example.com}", "Database={warehouse}", "Port={5439}",
                      "SSLMode={verify-full}", "ReadOnly={1}", "PWD={f}};ixture}"):
            self.assertIn(entry, connection)

    def test_snowflake_browser_and_key_pair(self):
        config = settings("snowflake", warehouse="QUERIES")
        sso = direct_options(config, "source", "snowflake", {"method": "snow-sso", "user": "qa"})
        self.assertEqual(sso["Authenticator"], "externalbrowser")
        self.assertNotIn("PWD", sso)
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "example.p8"
            path.touch()
            key = direct_options(config, "source", "snowflake",
                                 {"method": "snow-key", "user": "qa", "key_path": str(path), "key_passphrase": "fixture"})
            self.assertEqual(key["Authenticator"], "SNOWFLAKE_JWT")
            self.assertEqual(key["PRIV_KEY_FILE"], str(path))
            self.assertEqual(key["PRIV_KEY_FILE_PWD"], "fixture")

    def test_synapse_service_principal_uses_encrypted_pool_connection(self):
        options = direct_options(settings("synapse", database="pool"), "source", "synapse",
                                 {"method": "entra-service", "client_id": "app-id", "token": "fixture"})
        self.assertEqual(options["Authentication"], "ActiveDirectoryServicePrincipal")
        self.assertEqual(options["Server"], "tcp:server.example.com,1433")
        self.assertEqual(options["Database"], "pool")
        self.assertEqual(options["TrustServerCertificate"], "no")
        self.assertEqual((options["UID"], options["PWD"]), ("app-id", "fixture"))
        with self.assertRaisesRegex(ValidationError, "dedicated"):
            direct_options(settings("synapse", host="workspace-ondemand.sql.azuresynapse.net", database="pool"),
                           "source", "synapse", {"method": "entra", "user": "qa@example.com"})

    def test_databricks_uses_tokens_or_oauth_for_both_driver_families(self):
        config = settings("databricks", http_path="/sql/1.0/warehouses/test")
        service = direct_options(config, "source", "databricks",
                                 {"method": "dbx-service", "client_id": "app-id", "token": "fixture"})
        self.assertEqual((service["AuthMech"], service["Auth_Flow"]), (11, 1))
        self.assertEqual((service["Auth_Client_ID"], service["Auth_Client_Secret"]), ("app-id", "fixture"))
        token = direct_options(config, "source", "databricks", {"method": "dbx-pat", "token": "fixture"})
        self.assertEqual((token["AuthMech"], token["UID"]), (3, "token"))
        browser = {"method": "dbx-browser", "cache_passphrase": "fixture"}
        oss = odbc_connection(config, "source", "databricks", browser,
                              lambda: ["Databricks OSS ODBC Driver", "Databricks ODBC Driver"])
        legacy = odbc_connection(config, "source", "databricks", browser, lambda: ["Databricks ODBC Driver"])
        self.assertIn("EnableTokenCache={0}", oss)
        self.assertNotIn("PWD=", oss)
        self.assertIn("Auth_Flow={2}", legacy)
        self.assertIn("PWD={fixture}", legacy)
        with self.assertRaises(ValidationError):
            request_auth({**config, "source_authentication": "password"}, {}, "source", "databricks")

    def test_direct_connection_button_reaches_the_selected_driver(self):
        app = create_app()
        client = app.test_client()
        nonce = re.search(r'name="migration-nonce" content="([^"]+)"', client.get("/").text).group(1)
        form = {**settings("redshift", database="warehouse"), "side": "source",
                "source_authentication": "password", "source_user": "qa", "source_password": "fixture"}
        connection = MagicMock()
        cursor = connection.cursor.return_value
        cursor.description = [("test",)]
        cursor.fetchmany.return_value = [(1,)]
        with (
            patch("pyodbc.drivers", return_value=["Amazon Redshift ODBC Driver (x64)"]),
            patch("pyodbc.connect", return_value=connection) as driver,
        ):
            response = client.post("/check-connection", data=form, headers={"X-Migration-Nonce": nonce})
        self.assertEqual(response.status_code, 200)
        self.assertIn("Server={server.example.com}", driver.call_args.args[0])
        cursor.execute.assert_called_once_with("SELECT 1")
        self.assertNotIn("source_password", configuration(form))
        self.assertNotIn("fixture", response.text)
