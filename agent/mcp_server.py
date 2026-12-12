"""Run MigrationCheck locally over MCP stdio."""

import argparse
from pathlib import Path
from typing import NotRequired, TypedDict
from uuid import uuid4

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from migration_check.jobs import compare_paths, compare_sample, file_settings, file_summary, offline_summary
from migration_check.offline import validate_all
from migration_check.reports import report
from migration_check.rule_draft import validate_draft


class FileSummary(TypedDict):
    status: str
    evidence: str
    rows: list[int]
    profile: str
    partial: bool
    columns_compared: int
    difference_count: int
    difference_unit: str
    report: NotRequired[str]


class OfflineSummary(TypedDict):
    status: str
    evidence: str
    checks: int
    directions: int
    failures: int
    failed_scenarios: list[str]
    report: NotRequired[str]


class RuleSummary(TypedDict):
    status: str
    evidence: str
    cases: int


def build_server(source=None, target=None, config=None, report_dir=None):
    settings = file_settings(config)
    server = MCPServer(
        "MigrationCheck",
        instructions="Use synthetic checks to verify the tool. Only compare_exports checks user data. "
                     "Report partial matches as limited to selected columns. No live connections are available.",
        log_level="WARNING",
    )
    read_only = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
    validation = read_only if report_dir is None else ToolAnnotations(
        readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False
    )

    def finish(result, summary, save_report):
        if save_report:
            if report_dir is None:
                raise ToolError("Report writing is disabled. Configure --report-dir at startup.")
            try:
                name = f"migrationcheck-{uuid4().hex}.xlsx"
                workbook = report(result)
                with (report_dir / name).open("xb") as output:
                    output.write(workbook)
                summary["report"] = name
            except Exception:
                raise ToolError("Could not save the workbook. Check the local report folder.") from None
        return summary

    @server.tool(annotations=validation)
    def run_offline_checks(save_report: bool = False) -> OfflineSummary:
        """Run synthetic platform checks on local DuckDB. No live database access. Optionally save Excel."""
        result = validate_all()
        summary = offline_summary(result)
        summary["failed_scenarios"] = [row[0] for row in result["details"]]
        return finish(result, summary, save_report)

    @server.tool(annotations=validation)
    def run_sample(save_report: bool = False) -> FileSummary:
        """Compare bundled CSVs with intentional differences. Rows are [source, target]. Optionally save Excel."""
        result = compare_sample()
        return finish(result, file_summary(result, "Synthetic sample"), save_report)

    @server.tool(annotations=read_only)
    def check_rule(rule: dict, cases: list[dict]) -> RuleSummary:
        """Test a canonicalization rule (type, strict, null) on synthetic cases with source, target and
        boolean match. Include both a match and a mismatch. Use strings for exact decimals. No API calls."""
        try:
            validate_draft({"rule": rule, "cases": cases})
        except ValueError as exc:
            raise ToolError(str(exc)) from None
        return {"status": "Rule verified against supplied cases", "cases": len(cases),
                "evidence": "Supplied examples"}

    if source is not None and target is not None:
        @server.tool(annotations=validation)
        def compare_exports(save_report: bool = False) -> FileSummary:
            """Compare the pair selected at startup. Rows are [source, target]. A partial match covers
            selected columns only. Optional local Excel contains sensitive differences. Ask before saving."""
            try:
                result = compare_paths(source, target, settings)
            except Exception:
                # Parser errors can contain data, column names or private file paths.
                raise ToolError("Export comparison could not complete. Check files, rules and row budget "
                                "in the local app.") from None
            return finish(result, file_summary(result), save_report)

    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="Approved source export")
    parser.add_argument("--target", type=Path, help="Approved target export")
    parser.add_argument("--config", type=Path, help="File comparison JSON for this pair")
    parser.add_argument("--report-dir", type=Path, help="Existing private folder for requested workbooks")
    args = parser.parse_args()
    if bool(args.source) != bool(args.target) or (args.config and not args.source):
        parser.error("Supply --source and --target together before using --config.")
    if args.report_dir and not args.report_dir.is_dir():
        parser.error("Choose an existing report directory.")
    if args.source:
        for path in (args.source, args.target):
            if not path.is_file() or path.suffix.lower() not in (".csv", ".xlsx", ".xlsm"):
                parser.error("Choose existing CSV, XLSX or XLSM exports.")
    try:
        server = build_server(**vars(args))
    except (OSError, ValueError):
        parser.error("Check the local file comparison configuration.")
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
