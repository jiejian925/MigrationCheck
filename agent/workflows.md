# Validation workflows

Run commands from the source folder using its Python environment. The Windows build also provides the validation interface and the offline report flag.

| Mode | Inputs | Evidence |
| --- | --- | --- |
| Offline platform suite | Built-in synthetic fixtures | Expected and actual outcomes for each migration direction |
| Files | CSV or Excel exports from the same migration batch | Row comparison across selected columns, including duplicates |
| Ref table | Two reachable tables and selected dimensions | Row counts and distinct value frequencies per column |
| Fact table | Two reachable tables, aligned filters, numeric measures | Dimension frequencies and exact sums within the selected scope |
| SQL results | One read-only SELECT per side and an optional unique key | Missing or changed rows, or differences in duplicate counts |

## Run offline or file checks

With the [optional MCP server](MCP.md), use `run_offline_checks` for synthetic verification or `compare_exports` for the pair selected at startup. Check `partial` and `difference_unit` before describing a result. Use the following commands for the local CLI.

```powershell
.\.venv\Scripts\python.exe -m agent.run offline --report offline-checks.xlsx
.\.venv\Scripts\python.exe -m agent.run files migration_check\samples\source.csv migration_check\samples\target.csv --report sample-comparison.xlsx
```

For file checks, `--config` accepts JSON with the app's file comparison options, including column mappings, rules, keys, sheet names, and delimiters. [Example file job](examples/file-job.json).

The runner prints one JSON object with the status and report path. Exit code 0 means the selected checks passed, 2 means differences or scenario failures were found, and 3 means the request could not complete. Provide a new report path for each run.

## Run a live validation

1. Confirm authorization, matching snapshots, and scope. Use read-only data permissions. Consult the [connection guide](../README.md#configure-a-database-connection) and let the user enter credentials in the local app.
2. Test both connections separately. For Ref and Fact, enter the table names. For Fact, align the date window or per-side filters and select measures to sum. For SQL, use one reviewed SELECT per side and confirm a key is unique before using it.
3. Review mapped columns, types, time zones, and any tolerance. Run the check and retain the workbook. If a scan stops early or a type is unsupported, narrow the scope or agree on a mapping before repeating the check.

## Interpret the report

- **Matched selected columns** covers the mapped columns. Ref and Fact can match even when values are swapped between individual rows.
- **Differences** contains row or value evidence. **Columns and rules** lists the mappings and overrides. **Platform SQL** appears in offline reports and shows the generated queries.
- Preserve decimal precision, typed NULL, literal strings, and duplicate counts while investigating differences. Confirm intentional time or case normalization with the project owner.
- Keep credentials, private endpoints, production rows, and sensitive reports out of shared issues and repositories. Show any reproduction with synthetic data.
