"""Shared validation jobs for the desktop UI, CLI and local MCP server."""

import csv
import json
from contextlib import ExitStack
from pathlib import Path
from zipfile import BadZipFile
from zoneinfo import ZoneInfoNotFoundError

from .core import ValidationError, compare
from .inputs import file_input

FILE_SETTINGS = (
    "mapping", "rules", "key", "strict", "source_zone", "target_zone", "max_rows",
    "source_sheet", "target_sheet", "source_delimiter", "target_delimiter",
)
MAX_FILE_BYTES = 48 * 1024 * 1024


def file_settings(path):
    """Accept the CLI's native JSON and the string values saved by the UI."""
    raw = json.loads(path.read_text(encoding="utf-8-sig")) if path else {}
    if not isinstance(raw, dict) or raw.get("mode", "file") != "file":
        raise ValidationError("Choose a file comparison configuration.")
    config = {k: raw[k] for k in FILE_SETTINGS if k in raw}
    for name in ("mapping", "rules"):
        if isinstance(config.get(name), str):
            config[name] = json.loads(config[name] or "{}")
    strict = config.get("strict", False)
    if not isinstance(strict, bool) and strict not in ("on", ""):
        raise ValidationError("Use a boolean for strict comparison.")
    config["strict"] = strict is True or strict == "on"
    for name, value in config.items():
        if name in ("mapping", "rules", "strict"):
            continue
        if name == "max_rows" and type(value) is int and value > 0:
            continue
        if not isinstance(value, str):
            raise ValidationError(f"Invalid file setting for {name}.")
    return config


def compare_scoped(left, right, config, scope):
    scope["Source time zone"] = config.get("source_zone") or "As supplied"
    scope["Target time zone"] = config.get("target_zone") or "As supplied"
    scope["Row budget per side"] = config.get("max_rows") or "200000"
    if config.get("key") and config["mode"] in ("file", "sql"):
        scope["Unique key"] = config["key"]
    if config["mode"] == "fact":
        scope["Absolute measure tolerance"] = config.get("tolerance") or "0"
    result = compare(left, right, config)
    result["scope"] = scope
    return result


def compare_exports(files, config):
    scope = {}
    sources = []
    with ExitStack() as stack:
        for side, (name, stream) in zip(("source", "target"), files, strict=True):
            sheet = config.get(side + "_sheet")
            delimiter = config.get(side + "_delimiter") or ","
            scope[side.title()] = name
            if sheet:
                scope[side.title() + " worksheet"] = sheet
            sources.append(stack.enter_context(file_input(name, stream, sheet, delimiter)))
        return compare_scoped(*sources, {**config, "mode": "file"}, scope)


def compare_paths(source, target, config):
    try:
        if source.stat().st_size + target.stat().st_size > MAX_FILE_BYTES:
            raise ValidationError("The combined files exceed 48 MiB.")
        with source.open("rb") as left, target.open("rb") as right:
            return compare_exports([(source.name, left), (target.name, right)], config)
    except (csv.Error, BadZipFile, ZoneInfoNotFoundError) as exc:
        raise ValidationError("Check the export formats and time zone names.") from exc


def compare_sample():
    samples = Path(__file__).parent / "samples"
    result = compare_paths(samples / "source.csv", samples / "target.csv", {})
    result["scope"]["Evidence"] = "Built-in sample files"
    return result


def file_summary(result, evidence="Supplied exports"):
    summary = {k: result[k] for k in ("status", "rows", "partial", "profile", "difference_count")}
    summary["evidence"] = evidence
    summary["difference_unit"] = "unique keys" if "Unique key" in result["scope"] else "distinct row values"
    summary["columns_compared"] = len(result["columns"])
    return summary


def offline_summary(result):
    return {"status": result["status"], "checks": len(result["checks"]),
            "directions": len(result["preview_checks"]), "failures": len(result["details"]),
            "evidence": "Synthetic offline verification"}
