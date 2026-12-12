"""Run account-free MigrationCheck workflows and emit a JSON result."""

import argparse
import json
from pathlib import Path

from migration_check.jobs import compare_paths, file_settings, file_summary, offline_summary
from migration_check.offline import validate_all
from migration_check.reports import report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    jobs = parser.add_subparsers(dest="mode", required=True)
    offline = jobs.add_parser("offline", help="Verify SQL directions using synthetic data.")
    files = jobs.add_parser("files", help="Compare local Excel or CSV exports.")
    files.add_argument("source", type=Path)
    files.add_argument("target", type=Path)
    files.add_argument("--config", type=Path)
    for job in (offline, files):
        job.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.report.exists():
            raise FileExistsError("Choose a new report path.")
        if args.mode == "offline":
            result = validate_all()
            summary = offline_summary(result)
            code = 2 if result["details"] else 0
        else:
            result = compare_paths(args.source, args.target, file_settings(args.config))
            summary = file_summary(result)
            code = 2 if result["status"] == "Differences found" else 0
        workbook = report(result)
        with args.report.open("xb") as output:
            output.write(workbook)
        print(json.dumps({**summary, "report": str(args.report)}))
        return code
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "Could not complete", "error": str(exc)}))
        return 3
    except Exception:
        # Workbook parsers can raise implementation-specific errors containing private metadata.
        print(json.dumps({"status": "Could not complete",
                          "error": "Check the input files, comparison settings and report destination."}))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
