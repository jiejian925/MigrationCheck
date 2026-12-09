"""Run account-free MigrationCheck workflows and emit a JSON result."""

import argparse
import base64
import json
import re
from contextlib import ExitStack
from pathlib import Path

from migration_check.offline import validate_all
from migration_check.server import create_app, report

FILE_SETTINGS = (
    "mapping", "rules", "key", "strict", "source_zone", "target_zone", "max_rows",
    "source_sheet", "target_sheet", "source_delimiter", "target_delimiter",
)


def compare_files(source, target, config_path):
    settings = json.loads(config_path.read_text(encoding="utf-8-sig")) if config_path else {}
    if not isinstance(settings, dict):
        raise ValueError("File job configuration must be a JSON object.")
    fields = {"mode": "file"}
    for name in FILE_SETTINGS:
        if name in settings:
            value = settings[name]
            if name in ("rules", "mapping") and isinstance(value, dict):
                value = json.dumps(value)
            elif name == "strict" and isinstance(value, bool):
                value = "on" if value else ""
            fields[name] = str(value)
    with ExitStack() as stack:
        client = stack.enter_context(create_app().test_client())
        nonce = re.search(r'name="migration-nonce" content="([^"]+)"', client.get("/").text).group(1)
        for side, path in (("source", source), ("target", target)):
            fields[side + "_file"] = (stack.enter_context(path.open("rb")), path.name)
        response = client.post("/compare", data=fields, headers={"X-Migration-Nonce": nonce})
        payload = response.get_json()
    if response.status_code != 200:
        raise ValueError(payload.get("error", "File comparison could not complete.") if payload else
                         "File comparison could not complete. Check the file size and format.")
    summary = {key: payload[key] for key in ("status", "rows", "partial", "profile")}
    summary["evidence"] = "Supplied exports"
    return summary, base64.b64decode(payload["report"]), 2 if payload["status"] == "Differences found" else 0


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
            summary = {"status": result["status"], "checks": len(result["checks"]),
                       "failures": len(result["details"]), "evidence": "Synthetic offline verification"}
            workbook, code = report(result), 2 if result["details"] else 0
        else:
            summary, workbook, code = compare_files(args.source, args.target, args.config)
        with args.report.open("xb") as output:
            output.write(workbook)
        print(json.dumps({**summary, "report": str(args.report)}))
        return code
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "Could not complete", "error": str(exc)}))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
