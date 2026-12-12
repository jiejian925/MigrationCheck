"""Local web interface and report generation."""

import base64
import csv
import json
import secrets
from contextlib import ExitStack

from flask import Flask, abort, jsonify, render_template, request

from .connections import CONNECTION_FIELDS
from .core import ValidationError
from .inputs import PLATFORM_TABLES, PLATFORMS, database_input, request_auth, statement
from .jobs import MAX_FILE_BYTES, compare_exports, compare_scoped, compare_sample
from .reports import report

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


def create_app():
    app = Flask(__name__)
    app.config.update(MAX_CONTENT_LENGTH=MAX_FILE_BYTES,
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
            if form.get("demo") == "yes":
                result = compare_sample()
            elif config["mode"] == "file":
                files = []
                for side in ("source", "target"):
                    upload = request.files.get(side + "_file")
                    if not upload or not upload.filename:
                        raise ValidationError(f"Choose a {side} file.")
                    files.append((upload.filename, upload.stream))
                result = compare_exports(files, config)
            else:
                scope = {}
                for side in ("source", "target"):
                    scope[side.title()] = PLATFORMS.get(config[side + "_platform"], "")
                    scope[side.title() + " query"] = statement(config, side)
                with ExitStack() as stack:
                    left = connect(stack, config, "source")
                    right = connect(stack, config, "target")
                    result = compare_scoped(left, right, config, scope)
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
