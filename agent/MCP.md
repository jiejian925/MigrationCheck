# MigrationCheck MCP server

Run local validation from a Model Context Protocol (MCP) client that supports stdio. The default setup uses synthetic data. You can also give the server a specific pair of exports. Use the desktop app for live database connections.

## Install from source on Windows

Open PowerShell in the repository root with Python 3.13 installed. These commands create a separate environment under the ignored build folder, install the [official MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) and offline dependencies, then exercise the server with a real stdio client.

```powershell
py -3.13 -m venv build\mcp-env
.\build\mcp-env\Scripts\python.exe -m pip install -r requirements-mcp.txt
.\build\mcp-env\Scripts\python.exe -m unittest discover -s tests -p test_mcp.py -v
```

## Connect a client

Replace `C:/MigrationCheck` with the folder containing this project's README. In a client supporting JSON server configuration and a working directory, add the following entry to your existing servers. The client launches the process. No port, database driver or API token is required.

```json
{
  "mcpServers": {
    "migrationcheck": {
      "command": "C:/MigrationCheck/build/mcp-env/Scripts/python.exe",
      "cwd": "C:/MigrationCheck",
      "args": ["-m", "agent.mcp_server"]
    }
  }
}
```

For clients with separate fields, use the same executable, working directory and arguments. Restart the client after changing settings. Ask it to **run the MigrationCheck sample and explain what the count means**. Expect four source rows, four target rows and four distinct row values with differing occurrence counts.

| Tool | When to use it |
| --- | --- |
| `run_sample` | Check installation with two small CSVs containing intentional differences. |
| `run_offline_checks` | Verify 270 synthetic scenarios covering 30 migration directions. This does not verify vendor sign-in, network or live SQL behavior. |
| `check_rule` | Test a rule against synthetic matching and differing examples. No model endpoint is called. |
| `compare_exports` | Compare the CSV, XLSX or XLSM pair selected at startup. This tool appears only when both files are configured. |

For example, call `check_rule` with these arguments to verify decimal handling.

```json
{
  "rule": {"type": "decimal"},
  "cases": [
    {"source": "5.00", "target": 5, "match": true},
    {"source": "5.01", "target": 5, "match": false}
  ]
}
```

## Compare an approved pair

Replace the `args` array in the client settings. Start with these bundled files and an [example configuration](examples/file-job.json).

```json
["-m", "agent.mcp_server",
 "--source", "C:/MigrationCheck/migration_check/samples/source.csv",
 "--target", "C:/MigrationCheck/migration_check/samples/target.csv",
 "--config", "C:/MigrationCheck/agent/examples/file-job.json"]
```

For a real job, select two trusted local exports from the same migration batch. Keep them outside the checkout. Omit `--config` for migration defaults or supply a saved Files configuration. The server reads settings once at startup and reopens the selected files on each run. Restart when you change jobs. The combined file limit is 48 MiB. The default row budget is 200,000 per side.

Ask the client to **compare the configured exports and tell me whether the comparison covered every column**. Tool calls cannot select paths, change mappings, submit queries or supply credentials. The client receives summary data including counts and scope. It can share these with its model provider. Check your organization's policy before using private data.

- `rows` lists source then target. A partial match covers only mapped columns.
- `difference_count` counts differing unique keys when a key is set. Otherwise it counts distinct normalized row values with unequal frequencies. One changed row can contribute two entries.
- A tool error means the comparison did not finish. Check the local app for details. Differences in a completed comparison are a valid outcome.

## Optional Excel evidence

Create a private directory outside the repository. Append `"--report-dir", "C:/Private/Reports"` to the startup arguments and restart. Then request `save_report: true` on a comparison or offline check. Each request creates a new workbook and returns just its generated filename. By default no workbook is written. Reports can contain sensitive row values and file names. Keep them local. The Differences worksheet includes at most 2,000 entries. The run summary records the full count.
