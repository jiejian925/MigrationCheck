"""Offline conformance checks for supported migration directions."""

from datetime import date
from decimal import Decimal
from itertools import permutations

from .core import VERSION, compare
from .inputs import PLATFORM_TABLES, PLATFORMS, SQL_DIALECTS, Input, identifier, statement

CASES = (
    ("Ref matching", "ref", "", False, 4),
    ("Ref value drift", "ref", "", True, 4),
    ("Fact date window matching", "fact", "date", False, 2),
    ("Fact date window drift", "fact", "date", True, 2),
    ("Fact integer date matching", "fact", "integer", False, 2),
    ("Fact integer date drift", "fact", "integer", True, 2),
    ("Fact WHERE matching", "fact", "where", False, 2),
    ("SQL matching with duplicates", "sql", "", False, 4),
    ("SQL duplicate drift", "sql", "", True, 4),
)


def fixture_rows(side, mode, drift):
    amount = Decimal("9007199254740993.123456")
    modified = side == "target" and drift
    rows = [
        (1, " North " if side == "source" else "north",
         amount + (Decimal(".000001") if mode == "fact" and modified else Decimal(0)),
         date(2026, 1, 1), 20260101, None),
        (2, "north" if not (mode == "ref" and modified) else "south",
         Decimal("2.50"), date(2026, 1, 31), 20260131, "__NULL__"),
        (3, "east", Decimal("1"), date(2026, 2, 1), 20260201, ""),
        (3 if not (mode == "sql" and modified) else 4, "east",
         Decimal("1"), date(2026, 2, 1), 20260201, ""),
    ]
    if mode == "fact" and side == "target":
        rows[2] = (9, "outside filter", Decimal("199"), date(2026, 2, 1), 20260201, "")
    return rows if side == "source" else rows[::-1]


def fixture_query(platform, side, mode, date_kind):
    table = PLATFORM_TABLES[platform]
    syntax = identifier(table, platform)
    projection = "*" if side == "source" else "note, day_id, business_day, amount, region, order_id"
    sql = (f"SELECT TOP 20 {projection} FROM {syntax}" if platform in ("synapse", "teradata")
           else f"SELECT {projection} FROM {syntax} LIMIT 20")
    return statement({
        "mode": mode, side + "_platform": platform, side + "_table": table,
        side + "_sql": sql, side + "_date_kind": date_kind,
        side + "_date": "business_day" if date_kind != "integer" else "day_id",
        side + "_where": "day_id BETWEEN 20260101 AND 20260131" if date_kind == "where" else "",
        "start": "2026-01-01", "end": "2026-01-31",
    }, side)


def fixture_result(platform, side, mode, date_kind, drift, count):
    import duckdb
    from sqlglot import exp, parse_one

    query = fixture_query(platform, side, mode, date_kind)
    translated = parse_one(query, read=SQL_DIALECTS[platform])
    tables = list(translated.find_all(exp.Table))
    if len(tables) != 1 or tables[0].name.casefold() != "orders":
        raise ValueError("Fixture query did not resolve the expected orders table.")
    # Map the parsed vendor namespace to the local fixture. Columns, filters, and limits
    # remain in the AST and are translated and executed by the local engine.
    tables[0].set("this", exp.to_identifier("fixture_orders"))
    tables[0].set("db", None)
    tables[0].set("catalog", None)
    with duckdb.connect(config={
        "enable_external_access": "false", "autoinstall_known_extensions": "false",
        "autoload_known_extensions": "false", "threads": "1",
    }) as db:
        db.execute("""CREATE TABLE fixture_orders (
            order_id BIGINT, region VARCHAR, amount DECIMAL(38, 6),
            business_day DATE, day_id INTEGER, note VARCHAR)""")
        db.executemany("INSERT INTO fixture_orders VALUES (?, ?, ?, ?, ?, ?)", fixture_rows(side, mode, drift))
        db.execute(translated.sql(dialect="duckdb"))
        columns = [entry[0] for entry in db.description]
        rows = db.fetchall()
    if len(rows) != count:
        raise ValueError(f"Expected {count} fixture rows, got {len(rows)}.")
    if mode == "fact" and {row[3].day for row in rows} != {1, 31}:
        raise ValueError("Fact filtering did not retain both inclusive date boundaries.")
    if platform == "snowflake":
        columns = [name.upper() for name in columns]
    return query, columns, rows


def validate_all():
    fixtures = {}
    queries = {}
    for platform in PLATFORMS:
        for label, mode, date_kind, drift, count in CASES:
            for side in ("source", "target"):
                try:
                    query, columns, rows = fixture_result(platform, side, mode, date_kind, drift, count)
                    fixtures[platform, label, side] = (columns, rows)
                    queries[platform, mode, date_kind, side] = query
                except Exception as exc:
                    fixtures[platform, label, side] = f"{PLATFORMS[platform]}: {exc}"
    pairs = []
    checks = []
    failures = []
    for source, target in permutations(PLATFORMS, 2):
        for label, mode, date_kind, drift, count in CASES:
            a = fixtures[source, label, "source"]
            b = fixtures[target, label, "target"]
            expected = "Differences found" if drift else "Matched"
            name = f"{PLATFORMS[source]} → {PLATFORMS[target]} · {label}"
            if isinstance(a, str) or isinstance(b, str):
                actual = "Fixture could not run"
                explanation = " | ".join(problem for problem in (a, b) if isinstance(problem, str))
            else:
                try:
                    config = {"mode": mode}
                    if mode == "fact":
                        config["measures"] = "AMOUNT" if source == "snowflake" else "amount"
                    result = compare(Input(*a), Input(*b), config)
                    actual = result["status"]
                    explanation = str(result["checks"])
                except Exception as exc:
                    actual = "Comparison could not run"
                    explanation = str(exc)
            passed = actual == expected
            # Positive Fact cases verify the actual SUM, even when both queries return the same wrong answer.
            if passed and mode == "fact":
                expected_source = Decimal("9007199254740995.623456")
                expected_target = expected_source + (Decimal(".000001") if drift else Decimal(0))
                total = next(row for row in result["checks"] if row[0].startswith("SUM "))
                passed = (Decimal(total[1]), Decimal(total[2])) == (expected_source, expected_target)
            checks.append([name, expected, actual, passed])
            if not passed:
                failures.append([name, explanation, expected, actual])
        number_passed = sum(row[3] for row in checks[-len(CASES):])
        pairs.append([f"{PLATFORMS[source]} → {PLATFORMS[target]}",
                      len(CASES), number_passed, number_passed == len(CASES)])
    return {
        "status": "Offline platform checks passed" if not failures else "Offline platform checks found failures",
        "mode": "Offline platform checks",
        "profile": "Migration defaults",
        "version": VERSION,
        "scope": {"Evidence": "Synthetic datasets, platform SQL parsed and run on local DuckDB.",
                  "Live verification": "None. No vendor accounts, drivers, or endpoints used.",
                  "Platform directions": len(pairs), "Scenarios": len(checks)},
        "checks": checks,
        "preview_checks": pairs,
        "details": failures,
        "columns": {},
        "rules": {},
        "queries": [[PLATFORMS[platform], mode, kind, side, query]
                    for (platform, mode, kind, side), query in queries.items()],
        "detail_note": "Covers SQL generation, local filter execution, and comparison outcomes for these fixtures.",
    }
