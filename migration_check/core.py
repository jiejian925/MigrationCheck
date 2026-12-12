"""Deterministic comparison shared by all input modes."""

import json
import sqlite3
import tempfile
from datetime import date, datetime, time, timezone
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from zoneinfo import ZoneInfo

VERSION = "1"
TYPES = ("text", "integer", "decimal", "float", "boolean", "date", "time", "timestamp", "bytes")


class ValidationError(ValueError):
    pass


def time_value(value, zone):
    if value.tzinfo is None and zone:
        aware = value.replace(tzinfo=ZoneInfo(zone))
        if aware.utcoffset() != aware.replace(fold=1).utcoffset():
            raise ValidationError("Ambiguous or nonexistent local time. Supply an explicit UTC offset.")
        return aware
    return value


def canonical(value, rule, default_strict=False, zone=None):
    kind = rule.get("type")
    strict = rule.get("strict", default_strict)
    if value is None or (isinstance(value, str) and "null" in rule and value == rule["null"]):
        return ["null", None]
    try:
        if kind == "text" or (kind is None and isinstance(value, str)):
            text = str(value)
            return ["text", text if strict else text.strip().casefold()]
        if kind == "boolean" or (kind is None and isinstance(value, bool)):
            label = str(value).casefold()
            if label not in ("true", "false", "1", "0", "yes", "no", "t", "f"):
                raise ValueError()
            return ["boolean", label in ("true", "1", "yes", "t")]
        if kind in ("integer", "decimal", "float") or (
            kind is None and isinstance(value, (int, float, Decimal))
        ):
            number = Decimal(str(value))
            if not number.is_finite():
                if kind == "float" or isinstance(value, float):
                    return ["float", str(number)]
                raise ValueError()
            if kind == "integer" and number != number.to_integral_value():
                raise ValueError()
            if not number:
                return ["number", "0"]
            digits = number.as_tuple()
            end = len(digits.digits)
            while digits.digits[end - 1] == 0:
                end -= 1
            return ["number", ("-" if digits.sign else "") +
                    "".join(map(str, digits.digits[:end])) + "e" + str(digits.exponent + len(digits.digits) - end)]
        if kind == "timestamp" or (kind is None and isinstance(value, datetime)):
            stamp = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
            stamp = time_value(stamp, zone)
            label = "wall time" if stamp.tzinfo is None else "instant"
            if stamp.tzinfo is not None:
                stamp = stamp.astimezone(timezone.utc)
            return [label, stamp.isoformat(timespec="microseconds" if strict else "seconds")]
        if kind == "date" or (kind is None and isinstance(value, date)):
            if isinstance(value, datetime):
                if value.time() != time.min:
                    raise ValueError()
                value = value.date()
            return ["date", (value if isinstance(value, date) else date.fromisoformat(str(value))).isoformat()]
        if kind == "time" or (kind is None and isinstance(value, time)):
            clock = value if isinstance(value, time) else time.fromisoformat(str(value))
            return ["time", clock.isoformat(timespec="microseconds" if strict else "seconds")]
        if kind in (None, "bytes") and isinstance(value, (bytes, bytearray, memoryview)):
            return ["bytes", bytes(value).hex()]
    except (ValueError, InvalidOperation, OverflowError) as exc:
        if isinstance(exc, ValidationError):
            raise
        raise ValidationError(f"A value cannot be converted to {kind or 'its declared type'}.") from exc
    raise ValidationError(f"No rule is available for {kind or type(value).__name__}.")


def encode(value):
    # JSON arrays carry type and unambiguous field boundaries. JSON escapes delimiters.
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"))


def display_value(token):
    tag, value = token
    if tag == "null":
        return "NULL"
    if tag == "text":
        return json.dumps(value, ensure_ascii=False)
    if tag == "number":
        number = Decimal(value)
        return format(number, "f") if -12 <= number.adjusted() <= 30 else str(number)
    if tag == "boolean":
        return "true" if value else "false"
    return str(value)


def display_row(item, columns):
    if item is None:
        return None
    return " · ".join(f"{name}: {display_value(value)}" for name, value in zip(columns, json.loads(item)))


def rules_from(config, columns=None):
    rules = config.get("rules", {})
    if not isinstance(rules, dict):
        raise ValidationError("Column rules must be a JSON object.")
    for name, rule in rules.items():
        if columns is not None and name not in columns:
            raise ValidationError(f"Rule references an unknown source column: {name}")
        if not isinstance(rule, dict) or rule.keys() - {"type", "strict", "null"}:
            raise ValidationError(f"Invalid rule for {name}. Supported fields are type, strict, and null.")
        if ("type" in rule and rule["type"] not in TYPES
                or "strict" in rule and not isinstance(rule["strict"], bool)
                or "null" in rule and not isinstance(rule["null"], str)):
            raise ValidationError(f"Invalid rule value for {name}.")
    return rules


def align(left, right, mapping):
    for columns in (left, right):
        if any(not name.strip() for name in columns) or len(set(columns)) != len(columns):
            raise ValidationError("Each input requires nonempty, unique column names.")
    if not isinstance(mapping, dict):
        raise ValidationError("Column mapping must be a JSON object.")
    if not mapping:
        folds = {name.casefold(): name for name in right}
        left_names = {name.casefold() for name in left}
        if len(folds) != len(right) or len(left_names) != len(left):
            raise ValidationError("Case-insensitive names are ambiguous. Enter an explicit mapping.")
        missing = [name for name in left if name.casefold() not in folds]
        extra = [name for name in right if name.casefold() not in left_names]
        if missing or extra:
            raise ValidationError(f"Columns differ. Source only: {missing}. Target only: {extra}. Enter a mapping to continue.")
        mapping = {name: folds[name.casefold()] for name in left}
    if (any(not isinstance(value, str) for value in mapping.values())
            or set(mapping) - set(left) or set(mapping.values()) - set(right)
            or len(set(mapping.values())) != len(mapping)):
        raise ValidationError("Column mapping must pair existing columns one to one.")
    return mapping


def identifiers(raw, columns, label):
    names = [name.strip() for name in raw.split(",") if name.strip()]
    if set(names) - set(columns) or len(set(names)) != len(names):
        raise ValidationError(f"{label} must list distinct source columns included in the comparison.")
    return names


def add_counts(db, rows):
    db.executemany(
        "INSERT INTO counts VALUES (?, ?, ?, 1) ON CONFLICT(side, scope, item) DO UPDATE SET n=n+1",
        rows,
    )


def difference_details(db, scope, limit):
    return db.execute(
        """SELECT item, SUM(CASE side WHEN 0 THEN n ELSE 0 END),
           SUM(CASE side WHEN 1 THEN n ELSE 0 END), COUNT(*) OVER ()
           FROM counts WHERE scope=? GROUP BY item
           HAVING SUM(CASE side WHEN 0 THEN n ELSE -n END) != 0
           ORDER BY item LIMIT ?""",
        (scope, limit),
    ).fetchall()


def compare(left, right, config):
    mode = config["mode"]
    mapping = align(left.columns, right.columns, config.get("mapping", {}))
    columns = list(mapping)
    rules = rules_from(config, columns)
    measures = identifiers(config.get("measures", ""), columns, "Measures") if mode == "fact" else []
    if mode == "fact" and not measures:
        raise ValidationError("Select at least one numeric measure for Fact validation.")
    row_mode = mode in ("sql", "file")
    key = []
    if row_mode:
        key = identifiers(config.get("key", ""), columns, "Unique key")
    else:
        dimensions = identifiers(config.get("dimensions", ""), columns, "Dimensions")
        dimensions = dimensions or [name for name in columns if name not in measures]
        examined = set(dimensions) | set(measures)
        mapping = {name: target for name, target in mapping.items() if name in examined}
        columns = list(mapping)
        rules = {name: rule for name, rule in rules.items() if name in examined}
    budget = int(config.get("max_rows") or 200000)
    if budget < 1:
        raise ValidationError("The row budget must be positive.")
    tolerance = Decimal(str(config.get("tolerance") or "0")) if measures else Decimal(0)
    if not tolerance.is_finite() or tolerance < 0:
        raise ValidationError("Absolute measure tolerance must be finite and nonnegative.")
    row_counts = [0, 0]
    sums = [{}, {}]
    details, checks = [], []
    detail_limit = 2000
    strict = config.get("strict", False)
    indexes = []
    for source, labels in ((left, mapping), (right, mapping.values())):
        positions = {name: index for index, name in enumerate(source.columns)}
        indexes.append([positions[name] for name in labels])
    difference_count = 0

    with tempfile.TemporaryDirectory(prefix="migration-check-") as work, localcontext() as ctx:
        ctx.prec = 1000
        db = sqlite3.connect(Path(work) / "counts.sqlite")
        try:
            db.execute("CREATE TABLE counts(side INT, scope TEXT, item TEXT, n INT, PRIMARY KEY(scope,item,side))")
            db.execute("CREATE TABLE keyed(side INT, identity TEXT, item TEXT, PRIMARY KEY(identity,side))")
            for side, source in enumerate((left, right)):
                zone = config.get("source_zone" if side == 0 else "target_zone") or None
                batch = []
                for row in source.rows:
                    row_counts[side] += 1
                    if row_counts[side] > budget:
                        raise ValidationError(f"Row budget exceeded on the {'source' if side == 0 else 'target'}. "
                                              "Narrow the data range or increase the budget.")
                    try:
                        values = {
                            name: canonical(row[index], rules.get(name, {}), strict, zone)
                            for name, index in zip(columns, indexes[side])
                        }
                    except ValidationError as exc:
                        raise ValidationError(f"{'Source' if side == 0 else 'Target'} row {row_counts[side]}: {exc}") from exc
                    for name, label in zip(columns, mapping if side == 0 else mapping.values()):
                        source.tags.setdefault(label, set()).add(values[name][0])
                    if row_mode:
                        item = encode(list(values.values()))
                        if key:
                            identity = [values[name] for name in key]
                            if any(value[0] == "null" for value in identity):
                                raise ValidationError("The selected row key contains NULL.")
                            try:
                                db.execute("INSERT INTO keyed VALUES (?, ?, ?)", (side, encode(identity), item))
                            except sqlite3.IntegrityError as exc:
                                raise ValidationError("The selected row key is not unique after canonicalization.") from exc
                        else:
                            batch.append((side, "", item))
                    else:
                        batch.extend((side, name, encode(values[name])) for name in dimensions)
                        for name in measures:
                            tag, value = values[name]
                            if tag == "null":
                                continue
                            if tag != "number":
                                raise ValidationError(f"Measure {name} contains a non-finite or nonnumeric value.")
                            sums[side][name] = sums[side].get(name, Decimal(0)) + Decimal(value)
                    if len(batch) >= 2000:
                        add_counts(db, batch)
                        batch.clear()
                add_counts(db, batch)
            if not config.get("source_zone") or not config.get("target_zone"):
                # Equal wall times can compare directly. Instants need an explicit mapping to wall time.
                for name in columns:
                    tags = left.tags.get(name, set()) | right.tags.get(mapping[name], set())
                    if {"instant", "wall time"} <= tags and not all(
                        config.get(field) or "wall time" not in source.tags.get(column, set())
                        for field, source, column in (("source_zone", left, name), ("target_zone", right, mapping[name]))
                    ):
                        raise ValidationError(f"Column {name} mixes instants and wall times. Set a time zone for the wall-time side.")
            checks.append(["Row count", *row_counts, row_counts[0] == row_counts[1]])
            if key:
                count = 0
                changes = db.execute(
                    """SELECT a.identity, a.item, b.item FROM keyed a
                       LEFT JOIN keyed b ON b.identity=a.identity AND b.side=1
                       WHERE a.side=0 AND (b.item IS NULL OR a.item!=b.item)
                       UNION ALL
                       SELECT b.identity, NULL, b.item FROM keyed b WHERE b.side=1 AND NOT EXISTS
                       (SELECT 1 FROM keyed a WHERE a.side=0 AND a.identity=b.identity)"""
                )
                for identity, a, b in changes:
                    count += 1
                    if len(details) < detail_limit:
                        changed = [name for name, x, y in zip(columns, json.loads(a), json.loads(b)) if x != y] if a and b else []
                        details.append(["Key: " + display_row(identity, key), ", ".join(changed),
                                        display_row(a, columns), display_row(b, columns)])
                checks.append(["Rows by unique key", count, "", count == 0])
                difference_count = count
            else:
                for scope in [""] if row_mode else dimensions:
                    # Keep one group for the exact count even when previous scopes filled the preview.
                    mismatches = difference_details(db, scope, max(1, detail_limit - len(details)))
                    checks.append([scope or "Rows by occurrence count", "", "", not mismatches])
                    difference_count += mismatches[0][3] if mismatches else 0
                    for item, a, b, _ in mismatches:
                        if len(details) < detail_limit:
                            label = display_value(json.loads(item)) if scope else display_row(item, columns)
                            details.append([scope or "Row", label, a, b])
            for name in measures:
                a, b = (side.get(name) for side in sums)
                passed = a is b if a is None or b is None else abs(a - b) <= tolerance
                delta = str(abs(a - b)) if a is not None and b is not None else "NULL"
                checks.append([f"SUM {name}", str(a) if a is not None else "NULL",
                               str(b) if b is not None else "NULL", passed, delta])
                difference_count += int(not passed)
                if not passed and len(details) < detail_limit:
                    details.append([f"SUM {name}", f"Absolute difference: {delta}; tolerance: {tolerance}",
                                    str(a), str(b)])
        finally:
            db.close()
    if row_mode:
        difference_unit = "unique keys" if key else "distinct row values"
    else:
        difference_unit = "dimension values and measure sums"
        if not difference_count and row_counts[0] != row_counts[1]:
            # A measure-only Fact check can have equal sums despite missing rows.
            difference_unit = "row count"
            difference_count = 1
            details.append(["Row count", "", *row_counts])
    partial = set(mapping) != set(left.columns) or set(mapping.values()) != set(right.columns)
    return {
        "status": "Differences found" if not all(check[3] for check in checks) else
                  "Matched selected columns" if partial else "Matched",
        "checks": checks, "details": details, "difference_count": difference_count,
        "difference_unit": difference_unit, "key_columns": key,
        "detail_note": f"Showing {len(details):,} of {difference_count:,} difference entries. Checks cover all successfully read rows.",
        "rows": row_counts, "columns": mapping, "rules": rules, "mode": mode,
        "profile": "Strict" if strict else "Migration defaults", "version": VERSION, "partial": partial,
    }
