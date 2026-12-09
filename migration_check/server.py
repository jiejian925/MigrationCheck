"""Local web interface and report generation."""

import base64
import csv
import io
import json
import secrets
from contextlib import ExitStack
from pathlib import Path

from flask import Flask, abort, jsonify, render_template, request

from .connections import CONNECTION_FIELDS
from .core import ValidationError, compare
from .inputs import PLATFORM_TABLES, PLATFORMS, Input, database_input, file_input, request_auth, statement

MODES = (("ref", "Ref table", "Compare values and frequencies"),
         ("fact", "Fact table", "Compare filtered data and sums"),
         ("sql", "SQL results", "Compare query results row by row"),
         ("file", "Files", "Compare Excel or CSV exports"))
TEXT = ("mode", "source_zone", "target_zone", "key", "dimensions", "measures", "tolerance",
        "max_rows", "timeout", "bq_max_bytes", "start", "end")
SIDE_TEXT = ("platform", "table", "sql", "where", "date", "date_kind", "sheet", "delimiter", *CONNECTION_FIELDS)


def configuration(form):
    config = {name: form.get(name, "") for name in TEXT}
    for side in ("source", "target"):
        for item in SIDE_TEXT:
            name = f"{side}_{item}"
            config[name] = form.get(name, "")
    for name in ("rules", "mapping"):
        try:
            config[name] = json.loads(form.get(name) or "{}")
        except json.JSONDecodeError as exc:
            raise ValidationError(f"{name.capitalize()} must be valid JSON. Check line {exc.lineno}.") from exc
    config["strict"] = form.get("strict") == "on"
    return config


def demo_inputs():
    path = Path(__file__).parent / "samples"

    def load(name):
        with (path / name).open(encoding="utf-8", newline="") as stream:
            reader = csv.reader(stream)
            return Input(next(reader), list(reader))

    return load("source.csv"), load("target.csv")


def report(result):
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font, PatternFill

    book = Workbook(write_only=True)

    def sheet(name, labels, rows, widths):
        tab = book.create_sheet(name)
        tab.freeze_panes = "A2"
        for column, width in zip("ABCDE", widths):
            tab.column_dimensions[column].width = width
        header = []
        for label in labels:
            cell = WriteOnlyCell(tab, label)
            cell.fill = PatternFill("solid", fgColor="12473D")
            cell.font = Font(color="FFFFFF", bold=True)
            header.append(cell)
        tab.append(header)
        for row in rows:
            cells = []
            for value in row:
                if isinstance(value, str):
                    # openpyxl interprets leading '=' as a formula unless the cell type is explicit.
                    value = "".join(c for c in value if ord(c) >= 32 or c in "\t\n\r")
                    if len(value) > 32767:
                        value = value[:32753] + " … [truncated]"
                    cell = WriteOnlyCell(tab, value)
                    cell.data_type = "s"
                    cells.append(cell)
                else:
                    cells.append(value)
            tab.append(cells)

    settings = [["Result", result["status"]], ["Mode", result["mode"]],
                ["Profile", result["profile"]], ["Rule version", result["version"]],
                ["Detail coverage", result["detail_note"]]]
    settings.extend([label, value] for label, value in result["scope"].items())
    sheet("Run summary", ["Setting", "Value"], settings, [30, 75])
    if "queries" in result:
        sheet("Checks", ["Scenario", "Expected", "Actual", "Passed"], result["checks"], [88, 30, 30, 14])
    else:
        sheet("Checks", ["Check", "Source", "Target", "Matched", "Absolute difference"],
              result["checks"], [40, 30, 30, 14, 23])
    sheet("Differences", ["Check or key", "Value or changed columns", "Source", "Target"],
          result["details"], [30, 45, 45, 45])
    sheet("Columns and rules", ["Source column", "Target column", "Override"],
          ([a, b, json.dumps(result["rules"].get(a, {}))] for a, b in result["columns"].items()),
          [35, 35, 55])
    if "queries" in result:
        sheet("Platform SQL", ["Platform", "Mode", "Filter type", "Side", "Generated query"], result["queries"],
              [37, 14, 16, 12, 90])
    content = io.BytesIO()
    book.save(content)
    return content.getvalue()


def create_app():
    app = Flask(__name__)
    app.config.update(MAX_CONTENT_LENGTH=48 * 1024 * 1024,
                      TRUSTED_HOSTS=["127.0.0.1", "localhost"])
    nonce = secrets.token_urlsafe(24)

    @app.after_request
    def headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        return response

    @app.get("/")
    def index():
        return render_template("index.html", modes=MODES, platforms=PLATFORMS,
                               platform_tables=PLATFORM_TABLES, nonce=nonce)

    def verify_request():
        if not secrets.compare_digest(request.headers.get("X-Migration-Nonce", ""), nonce):
            abort(403)

    def connect(stack, config, side, query=None):
        platform = config[side + "_platform"]
        try:
            auth = request_auth(request.form, request.files, side, platform)
            if auth or query is not None:
                connection = database_input(config, side, auth=auth, query=query)
            else:
                connection = database_input(config, side)
            return stack.enter_context(connection)
        except ValidationError as exc:
            raise ValidationError(f"{side.title()} settings: {exc}") from exc
        except Exception as exc:
            # Vendor exceptions can include authentication data. Return only fixed guidance.
            if type(exc).__name__ in ("DefaultCredentialsError", "RefreshError", "Unauthorized"):
                explanation = "Google sign-in failed. Check the selected authentication method and credentials."
            elif type(exc).__name__ in ("Forbidden", "PermissionDenied"):
                explanation = "Access was denied. Check the billing project and read access."
            elif type(exc).__name__ in ("TimeoutError", "DeadlineExceeded"):
                explanation = "The connection or query timed out."
            elif exc.args and exc.args[0] == "28000":
                explanation = "Sign-in failed. Check the selected method, credentials, and your organization’s sign-in policy."
            elif exc.args and exc.args[0] == "IM002":
                explanation = "Windows could not find the 64-bit ODBC driver or data source. Check the installed driver or DSN name."
            else:
                explanation = "Check the connection details, driver, database access, and query."
            raise ValidationError(f"{side.title()} database: {explanation}") from exc

    @app.post("/check-connection")
    def check_connection():
        verify_request()
        side = request.form.get("side")
        if side not in ("source", "target"):
            abort(400)
        try:
            config = {side + "_" + setting: request.form.get(side + "_" + setting, "")
                      for setting in ("platform", *CONNECTION_FIELDS)}
            config["timeout"] = "120"
            with ExitStack() as stack:
                source = connect(stack, config, side, query="SELECT 1")
                if next(iter(source.rows), None) is None:
                    raise ValidationError(f"{side.title()} connection did not return a test row.")
            return jsonify(message=f"{side.title()} connection verified.")
        except ValidationError as exc:
            return jsonify(error=str(exc)), 422
        except Exception:
            return jsonify(error=f"{side.title()} database: The test query did not complete."), 422

    @app.post("/compare")
    def run():
        verify_request()
        try:
            form = request.form
            config = configuration(form)
            if config["mode"] not in dict((item[0], item[1]) for item in MODES):
                raise ValidationError("Select a validation mode.")
            with ExitStack() as stack:
                if form.get("demo") == "yes":
                    config = {"mode": "file"}
                    left, right = demo_inputs()
                    scope = {"Source": "Built-in source.csv", "Target": "Built-in target.csv"}
                elif config["mode"] == "file":
                    scope = {}
                    sources = []
                    for side in ("source", "target"):
                        upload = request.files.get(side + "_file")
                        if not upload or not upload.filename:
                            raise ValidationError(f"Choose a {side} file.")
                        scope[side.title()] = upload.filename
                        if config[side + "_sheet"]:
                            scope[side.title() + " worksheet"] = config[side + "_sheet"]
                        sources.append(stack.enter_context(file_input(
                            upload, config[side + "_sheet"], config[side + "_delimiter"] or ",")))
                    left, right = sources
                else:
                    scope = {}
                    for side in ("source", "target"):
                        scope[side.title()] = PLATFORMS.get(config[side + "_platform"], "")
                        scope[side.title() + " query"] = statement(config, side)
                    left = connect(stack, config, "source")
                    right = connect(stack, config, "target")
                scope["Source time zone"] = config.get("source_zone") or "As supplied"
                scope["Target time zone"] = config.get("target_zone") or "As supplied"
                scope["Row budget per side"] = config.get("max_rows") or "200000"
                if config.get("key") and config["mode"] in ("file", "sql"):
                    scope["Unique key"] = config["key"]
                if config["mode"] == "fact":
                    scope["Absolute measure tolerance"] = config.get("tolerance") or "0"
                result = compare(left, right, config)
            result["scope"] = scope
            result["report"] = base64.b64encode(report(result)).decode("ascii")
            result["details"] = result["details"][:15]
            return jsonify(result)
        except ValidationError as exc:
            return jsonify(status="Needs attention", error=str(exc)), 422
        except Exception as exc:
            from decimal import InvalidOperation
            from zoneinfo import ZoneInfoNotFoundError

            if isinstance(exc, (ValueError, csv.Error, InvalidOperation, ZoneInfoNotFoundError)):
                message = str(exc) or "Check the numeric fields, dates, and file format."
            else:
                message = ("Check the selected file format or connection settings, driver, and read-only access. "
                           f"Error type: {type(exc).__name__}.")
            return jsonify(status="Could not complete", error=message), 422

    @app.post("/offline")
    def offline():
        from .offline import validate_all

        verify_request()
        result = validate_all()
        return jsonify({
            "status": result["status"], "checks": result["preview_checks"],
            "details": result["details"][:15], "scenario_count": len(result["checks"]),
            "failure_count": len(result["details"]),
            "report": base64.b64encode(report(result)).decode("ascii"),
        })

    return app
