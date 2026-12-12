# MigrationCheck · Open-source cross-database table validation

**MigrationCheck** is an MIT-licensed Windows tool for validating data after a database migration. It compares two tables in different databases, checks SQL results row by row, and reconciles Excel or CSV exports. Supported connection profiles cover Teradata, BigQuery, Amazon Redshift, Snowflake, Azure Synapse dedicated SQL pools, and Databricks.

[Download for Windows](https://github.com/jiejian925/MigrationCheck/releases/latest) · [Project website](https://jiejian925.github.io/MigrationCheck/) · [Agent workflows](agent/SKILL.md) · [MCP setup](agent/MCP.md)

## Start

1. Extract the Windows package, keep its files together, and double-click **MigrationCheck.exe**. It includes Python and prefers a desktop WebView2 window. The system browser is the fallback.
2. Select **Try sample files** for an offline comparison. It contains duplicate rows, a changed region, and different column order.
3. Select **How to use** for the in-app tutorial. Choose a mode, configure both inputs, review the scope, select **Run validation**, and download the Excel report. Save and reload settings with **Save configuration** and **Load configuration**. Re-enter credentials or reselect files when loading a job.

From source, double-click **Launch.bat**. It uses 64-bit Python 3.13 and the Windows Python launcher, creates a local environment, installs pinned packages, and opens the interface. The first dependency installation needs package-index access.

## Use with an AI assistant

The optional [local MCP server](agent/MCP.md) runs from source. Ask your assistant to run the sample, check all 30 migration directions offline, test a canonicalization rule, or compare a pair of exports you select at startup. The assistant receives summaries. Detailed Excel evidence stays on your computer. Live database access remains in the desktop app.

## Configure a database connection

Use read-only identities and a matching migration batch on both sides. Choose **Direct endpoint** to enter platform settings in the app, or **Existing Windows DSN** to use a configured ODBC data source. Install the vendor’s 64-bit Windows driver first. BigQuery uses its Python SDK.

| Platform | Direct endpoint details | Sign-in supported in the app |
| --- | --- | --- |
| Teradata | Database or gateway hostname, HTTPS port (default 443), optional separate HTTP proxy | TD2 database password or LDAP. Use an existing DSN for site-specific SSO, trust configuration, or proxy authentication. [Teradata ODBC keywords](https://docs.teradata.com/r/Enterprise_IntelliFlex_Lake_VMware/ODBC-Driver-for-Teradata-User-Guide-20.00/ODBC-Application-Development/ODBC-Connection-Functions-and-Dialog/Keywords-for-SQLDriverConnect-and-SQLBrowseConnect) |
| BigQuery | Billing project (optional if supplied by the credential), optional job location | Google Application Default Credentials, including configured service account impersonation, or a service account JSON key. The identity needs permission to run jobs in the billing project and read the selected data. [Google Cloud authentication](https://docs.cloud.google.com/bigquery/docs/authentication) |
| Amazon Redshift | Cluster or workgroup endpoint, database, port (default 5439) | Database user and password. Use a Redshift ODBC 2.x DSN for IAM or federated sign-in. [AWS ODBC authentication](https://docs.aws.amazon.com/redshift/latest/mgmt/odbc20-authentication-ssl.html) |
| Snowflake | Account hostname, optional warehouse and database | Browser SSO, password with MFA where allowed, or a registered key pair. The key file stays at the local path you enter. Use a Snowflake DSN for other configured flows. [Snowflake ODBC settings](https://docs.snowflake.com/en/developer-guide/odbc/odbc-parameters) |
| Azure Synapse | Dedicated SQL hostname, pool name, port (default 1433) | SQL login, Microsoft Entra interactive sign-in, or Entra service principal application ID and client secret. Direct mode uses Microsoft ODBC Driver 18. Serverless pools remain outside this release. [Microsoft Entra ODBC settings](https://learn.microsoft.com/en-us/sql/connect/odbc/using-azure-active-directory) · [Synapse SQL authentication](https://learn.microsoft.com/en-us/azure/synapse-analytics/sql/authentication-microsoft-entra-connect-to-azure-sql) |
| Databricks | Server Hostname and HTTP Path from the SQL warehouse connection details | Browser OAuth, a Databricks service principal application ID and OAuth secret, or a workspace personal access token where allowed. For browser OAuth, the legacy 2.x driver requires a local token-cache passphrase. The OSS driver uses browser OAuth with its persistent token cache disabled in direct mode. [Databricks ODBC authentication](https://docs.databricks.com/aws/en/integrations/odbc/authentication) · [OSS driver settings](https://docs.databricks.com/aws/en/integrations/odbc-oss/) |

For Teradata, enter your company's database or gateway hostname in the server field. Enter a separate address such as `http://proxy.example.com:8080` only when IT supplies a forward proxy for the driver. The app passes that address as the Teradata ODBC `HTTPS_PROXY` option. A gateway URL with an application path, a VPN requirement, or a private routing setup needs the connection details approved by your IT team. [Teradata proxy settings](https://docs.teradata.com/r/Enterprise_IntelliFlex_Lake_VMware/ODBC-Driver-for-Teradata-User-Guide-17.20/ODBC-Driver-for-Teradata-Application-Development/Online-Certificate-Status-Protocol-OCSP-OCSP-Stapling-and-Certificate-Revocation-List-CRL/Proxy-Server-Support/Connection-String)

**Test connection** signs in and runs a minimal SELECT query. Validation checks table access. Live acceptance is pending for every platform and depends on your account policy, driver, network, and endpoint. Browser sign-in may open a vendor or identity-provider window. Saved configurations and reports omit credential fields and the Teradata proxy address. Drivers may manage their own sign-in caches. Use **Clear credentials** to remove credentials from the form.

## Verify without creating accounts

Select **Run offline checks** in the app. The suite exercises all 30 ordered pairs of the six platforms, with nine scenarios per direction. It generates the platform SQL, parses it using the relevant dialect, and executes the translated queries against local DuckDB tables. The comparison engine then checks the result against the expected match or difference. Scenarios include exact decimal totals, inclusive date boundaries, integer dates, reordered columns, and duplicate rows. The Excel report includes the generated SQL and every expected and actual outcome.

```powershell
.\.venv\Scripts\python.exe app.py --offline-report offline-platform-checks.xlsx
```

The executable accepts the same flag. The test uses synthetic data and makes no requests to vendor databases. It verifies the fixture queries and comparison logic. Vendor authentication, permissions, driver conversions, and live query semantics need a real connection. To compare a real migration without granting this tool database access, select **Files** and supply matched-snapshot Excel or CSV exports from both sides.

[SQLGlot dialects](https://sqlglot.com/) · [DuckDB Python type conversion](https://duckdb.org/docs/current/clients/python/conversion)

## Comparison behavior

- **Ref** compares row counts and value frequencies for each selected dimension. These checks do not detect values swapped between rows. Use SQL row comparison for that check.
- **Fact** adds exact numeric sums with an optional absolute tolerance. Enter a filter for each side or use the shared date window. Date fields are inclusive in the interface. Timestamp-to-date filters follow the database's date conversion settings, so use separate WHERE filters when the business date requires an explicit time zone.
- **SQL** accepts one SELECT per side, including a SELECT with a CTE. The comparison matches columns by name and ignores row order. Use an explicit mapping for renamed columns and an optional unique key for field-level differences. Use only configurations and queries you trust, with database permissions restricted to read access.
- **Files** accepts UTF-8 CSV, XLSX, and XLSM. Export formulas as verified values. CSV values start as text and blank fields stay distinct from database NULL. Apply explicit column types for numeric/date comparisons or when comparing CSV with Excel. Export long identifiers as text. Excel and database drivers may remove precision before data reaches the app.

Migration defaults ignore case and surrounding whitespace and compare time values to the second. Each column can override this with strict comparison. Strict mode uses the precision returned by the driver, up to microseconds for Python date and time objects. Typed NULL, the empty string, and literal text such as __NULL__ stay distinct unless an explicit file null marker is configured. Arrays, objects, and other types without canonical rules need an explicit SQL projection or manual mapping.

In **Comparison options**, use a column mapping such as {"customer_id":"cust_id","amount":"total"} to compare those pairs and mark unselected columns outside the comparison. Column rules such as {"customer_id":{"strict":true},"amount":{"type":"decimal"}} retain case for customer IDs and interpret amount as a decimal. For an unresolved mapping, see the [optional rule-drafting skill](skills/canonicalization-rules/SKILL.md).

Filters run in the database. Canonicalization and comparison run locally against bounded batches with temporary disk-backed counts. The default row budget is 200,000 per side. BigQuery also defaults to a 1 GiB billed scan limit. If a budget stops a run, narrow the range and rerun. Successful comparisons check all input rows in scope and report up to 2,000 difference entries. The report records the actual filters, mappings, and settings.

## Build and verify

Run **Build.bat** from source on Windows x64. PyInstaller writes the executable and dependencies to dist/MigrationCheck. Keep the whole directory when moving the executable.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe app.py --smoke-report build\offline-report.xlsx
.\.venv\Scripts\python.exe scripts\package_release.py
```

For live acceptance, prepare a matched batch and a second batch with seeded mismatches. Check Ref value counts, Fact date boundaries and measure sums, SQL duplicate counts and key matches, and a permission error with a restricted account. Compare equivalent runs through both Windows entries.
