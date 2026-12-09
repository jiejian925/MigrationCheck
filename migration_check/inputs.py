"""Read-only inputs for paired migrations and exported files."""

import csv
import json
import re
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, timedelta
from io import TextIOWrapper
from itertools import chain

from .connections import auth_fields, odbc_connection
from .core import ValidationError

PLATFORMS = {
    "teradata": "Teradata",
    "bigquery": "BigQuery",
    "redshift": "Amazon Redshift",
    "snowflake": "Snowflake",
    "synapse": "Azure Synapse (dedicated SQL pool)",
    "databricks": "Databricks",
}

# The display label is also used for historical job files and reports.
PLATFORM_TABLES = {
    "teradata": "migration.orders",
    "bigquery": "demo-project.migration.orders",
    "redshift": "public.orders",
    "snowflake": "MIGRATION.PUBLIC.ORDERS",
    "synapse": "dbo.orders",
    "databricks": "main.default.orders",
}
SQL_DIALECTS = {name: "tsql" if name == "synapse" else name for name in PLATFORMS}


@dataclass
class Input:
    columns: list
    rows: object
    tags: dict = field(default_factory=dict)


@contextmanager
def file_input(upload, sheet=None, delimiter=","):
    filename = upload.filename.lower()
    if filename.endswith(".csv"):
        if delimiter not in (",", ";", "\t", "|"):
            raise ValidationError("Select a supported CSV delimiter.")
        stream = TextIOWrapper(upload.stream, "utf-8-sig", newline="")
        try:
            reader = csv.reader(stream, delimiter=delimiter, strict=True)
            columns = next(reader, [])
            if not columns:
                raise ValidationError("The CSV file has no header.")

            def rows():
                for row in reader:
                    if len(row) != len(columns):
                        raise ValidationError(f"CSV line {reader.line_num} does not match the header width.")
                    yield row

            yield Input(columns, rows())
        finally:
            stream.detach()
    elif filename.endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook

        book = load_workbook(upload.stream, read_only=True, keep_links=False)
        try:
            if sheet and sheet not in book.sheetnames:
                raise ValidationError(f"Worksheet {sheet!r} is missing. Available sheets: {', '.join(book.sheetnames)}.")
            worksheet = book[sheet] if sheet else book.active

            def values():
                for cells in worksheet.iter_rows():
                    if any(cell.data_type in ("f", "e") for cell in cells):
                        raise ValidationError("The worksheet contains a formula or error cell. Export verified values before comparing.")
                    yield tuple(cell.value for cell in cells)

            records = values()
            header = list(next(records, ()))
            while header and header[-1] is None:
                header.pop()
            if not header:
                raise ValidationError("The worksheet has no header.")
            columns = ["" if name is None else str(name) for name in header]

            def rows():
                for record in records:
                    if any(value is not None for value in record[len(columns):]):
                        raise ValidationError("A worksheet row includes data beyond the last header.")
                    if any(value is not None for value in record):
                        yield record[:len(columns)]

            yield Input(columns, rows())
        finally:
            book.close()
    else:
        raise ValidationError("Use a UTF-8 .csv, .xlsx, or .xlsm file.")


def identifier(value, platform):
    parts = value.strip().split(".")
    if not all(re.fullmatch(r"[\w-]+(?: [\w-]+)*", part, flags=re.ASCII) for part in parts):
        raise ValidationError("Invalid table or column name. For unusual identifiers, use a custom SQL query.")
    if platform == "bigquery":
        return chr(96) + ".".join(parts) + chr(96)
    if platform == "synapse":
        return ".".join(f"[{part}]" for part in parts)
    if platform == "databricks":
        return ".".join(chr(96) + part + chr(96) for part in parts)
    if platform in ("teradata", "snowflake", "redshift"):
        return ".".join(part if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", part) else f'"{part}"' for part in parts)
    raise ValidationError("Select a supported platform.")


def read_query(query):
    import sqlparse
    from sqlparse import tokens

    statements = [stmt for stmt in sqlparse.parse(query) if str(stmt).strip()]
    if len(statements) != 1 or statements[0].get_type() != "SELECT":
        raise ValidationError("Enter one SELECT query. Use database credentials with read-only access.")
    if any(token.ttype in tokens.Keyword and token.normalized == "INTO"
           for token in statements[0].flatten()):
        raise ValidationError("SELECT INTO is not a validation query.")
    return str(statements[0]).strip().removesuffix(";")


def statement(config, side):
    platform = config[side + "_platform"]
    if config["mode"] == "sql":
        return read_query(config.get(side + "_sql", ""))
    table = identifier(config.get(side + "_table", ""), platform)
    query = f"SELECT * FROM {table}"
    if config["mode"] != "fact":
        return query
    predicate = config.get(side + "_where", "").strip()
    if predicate:
        return read_query(f"{query} WHERE ({predicate})")
    date_column = config.get(side + "_date", "")
    if not date_column or not config.get("start") or not config.get("end"):
        raise ValidationError("For each Fact input, enter a WHERE condition or a date column and shared dates.")
    start, end = (date.fromisoformat(config[name]) for name in ("start", "end"))
    if end < start:
        raise ValidationError("The end date must be on or after the start date.")
    column = identifier(date_column, platform)
    if config.get(side + "_date_kind") == "integer":
        return f"{query} WHERE {column} BETWEEN {int(start.strftime('%Y%m%d'))} AND {int(end.strftime('%Y%m%d'))}"
    if end == date.max:
        raise ValidationError("Use an end date before 9999-12-31.")
    upper = end + timedelta(days=1)
    column = f"CAST({column} AS DATE)"
    template = "CAST('{}' AS DATE)" if platform in ("synapse", "bigquery") else "DATE '{}'"
    return f"{query} WHERE {column} >= {template.format(start.isoformat())} AND {column} < {template.format(upper.isoformat())}"


@contextmanager
def database_input(config, side, auth=None, query=None):
    platform = config.get(side + "_platform")
    if platform not in PLATFORMS:
        raise ValidationError("Choose a platform for both inputs.")
    query = statement(config, side) if query is None else query
    auth = auth or {}
    timeout = int(config.get("timeout") or 600)
    if not 1 <= timeout <= 3600:
        raise ValidationError("Query timeout must be from 1 to 3600 seconds.")
    connection = config.get(side + "_connection", "").strip()
    if platform == "bigquery":
        from google.cloud import bigquery
        from google.oauth2 import service_account

        budget = int(config.get("bq_max_bytes") or 1073741824)
        if budget < 1:
            raise ValidationError("BigQuery scan limit must be positive.")
        credentials = None
        if auth.get("key") is not None:
            try:
                credentials = service_account.Credentials.from_service_account_info(
                    auth["key"], scopes=["https://www.googleapis.com/auth/cloud-platform"]
                )
            except (ValueError, TypeError) as exc:
                raise ValidationError("The Google service account key could not be read. Select a valid JSON key.") from exc
        project = connection or (credentials.project_id if credentials else None)
        location = config.get(side + "_bq_location", "").strip()
        if location and not re.fullmatch(r"[A-Za-z0-9-]+", location):
            raise ValidationError("Enter a valid BigQuery job location, such as US or europe-west2.")
        with bigquery.Client(project=project, credentials=credentials) as client:
            options = bigquery.QueryJobConfig(maximum_bytes_billed=budget)
            job = client.query(query, job_config=options, timeout=timeout, location=location or None)
            try:
                rows = job.result(timeout=timeout)
                yield Input([column.name for column in rows.schema], rows)
            finally:
                if not job.done(reload=False):
                    job.cancel(timeout=min(timeout, 10), retry=None)
        return

    import pyodbc

    connection_string = odbc_connection(config, side, platform, auth, pyodbc.drivers)
    db = pyodbc.connect(connection_string, timeout=timeout, autocommit=True)
    try:
        db.timeout = timeout
        cursor = db.cursor()
        try:
            cursor.execute(query)
            if cursor.description is None:
                raise ValidationError("The query did not return a tabular result.")
            blocks = iter(lambda: cursor.fetchmany(2048), [])
            yield Input([column[0] for column in cursor.description], chain.from_iterable(blocks))
        finally:
            cursor.close()
    finally:
        db.close()


def request_auth(form, files, side, platform):
    """Extract transient credentials independently of the saved job configuration."""
    method = form.get(side + "_authentication", "")
    if platform != "bigquery":
        direct = form.get(side + "_connect_mode") == "direct"
        return auth_fields(form, side, platform, method, direct)
    if method not in ("", "adc", "service-account"):
        raise ValidationError("Select Google credentials or a Google service account key.")
    if platform == "bigquery" and method == "service-account":
        upload = files.get(side + "_service_account")
        if not upload or not upload.filename:
            raise ValidationError("Choose a service account JSON key, or use Google credentials on this PC.")
        raw = upload.stream.read(65537)
        if len(raw) > 65536:
            raise ValidationError("The service account JSON key must be less than 64 KiB.")
        try:
            info = json.loads(raw)
        except (ValueError, UnicodeError) as exc:
            raise ValidationError("Select a valid Google service account JSON key.") from exc
        fields = ("project_id", "client_email", "private_key", "token_uri")
        if (not isinstance(info, dict) or info.get("type") != "service_account"
                or any(not isinstance(info.get(field), str) or not info[field].strip() for field in fields)
                or info["token_uri"] not in ("https://oauth2.googleapis.com/token", "https://accounts.google.com/o/oauth2/token")
                or info.get("universe_domain", "googleapis.com") != "googleapis.com"):
            raise ValidationError("Use a Google service account key for the standard Google Cloud environment.")
        # Accept only the fields needed to sign requests to Google's standard token endpoint.
        return {"key": {field: info[field] for field in fields} | {
            "private_key_id": info.get("private_key_id"), "token_uri": "https://oauth2.googleapis.com/token",
        }}
    return {}
