#!/usr/bin/env python3
"""Describe a Decision Mirror database without changing it.

Prints the schema version the file carries, the columns of every table, how
many rows each table holds, and which shapes the timestamps in each timestamp
column have. It opens the file read-only, so it never migrates, never writes a
byte, and it never prints anything the person wrote: only names and counts.
"""
from __future__ import annotations

import argparse
import re
import sqlite3
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from decision_mirror.storage.sqlite_store import SCHEMA_VERSION  # noqa: E402

# A column is a timestamp column when its name says so and it holds text.
TIMESTAMP_COLUMN = re.compile(r"(_at|_date)$", re.IGNORECASE)

_ISO = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?"
    r"(Z|[+-]\d{2}:\d{2})?$"
)


def timestamp_shape(value: str) -> str:
    """The shape of one stored timestamp, without repeating the value."""
    text = value.strip()
    if not text:
        return "empty string"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return "date only (YYYY-MM-DD)"
    if not _ISO.match(text):
        return "not an ISO 8601 timestamp"
    if text.endswith("Z"):
        return "ISO 8601, UTC marked Z"
    if text.endswith("+00:00"):
        return "ISO 8601, UTC marked +00:00"
    if text[-6] in "+-" and text[-3] == ":":
        return "ISO 8601, another UTC offset"
    return "ISO 8601, no UTC offset"


def connect_read_only(path: Path) -> sqlite3.Connection:
    """Open the file so that SQLite itself refuses any write."""
    uri = f"file:{path.as_posix()}?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def describe(path: Path) -> list[str]:
    connection = connect_read_only(path)
    lines: list[str] = []
    try:
        version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        lines.append(f"database: {path}")
        lines.append(f"schema version in the file: {version}")
        lines.append(f"schema version this build knows: {SCHEMA_VERSION}")
        if version > SCHEMA_VERSION:
            lines.append(
                "note: this file was written by a newer build; the app will "
                "refuse to open it and will not change it."
            )
        elif version < SCHEMA_VERSION:
            lines.append(
                "note: the app will upgrade this file when it next opens it, "
                "after copying it to <name>.bak-v" + str(version) + "."
            )

        tables = [
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
                "ORDER BY name"
            ).fetchall()
        ]
        lines.append(f"tables: {len(tables)}")
        lines.append("")

        for table in tables:
            count = connection.execute(
                f"SELECT count(*) FROM {table}"
            ).fetchone()[0]
            lines.append(f"{table}: {count} rows")
            columns = connection.execute(
                f"PRAGMA table_info({table})"
            ).fetchall()
            for column in columns:
                flags = []
                if column["pk"]:
                    flags.append("primary key")
                if column["notnull"]:
                    flags.append("not null")
                suffix = f" ({', '.join(flags)})" if flags else ""
                lines.append(
                    f"  {column['name']} {column['type']}{suffix}"
                )
                if TIMESTAMP_COLUMN.search(column["name"]) and count:
                    lines.extend(
                        _timestamp_lines(connection, table, column["name"])
                    )
            lines.append("")

        lines.extend(_evidence_origins(connection, tables))
        triggers = [
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'trigger' ORDER BY name"
            ).fetchall()
        ]
        lines.append("triggers: " + (", ".join(triggers) if triggers else "none"))
        return lines
    finally:
        connection.close()


def _evidence_origins(
    connection: sqlite3.Connection, tables: list[str]
) -> list[str]:
    """How many observations came from each evidence origin (F3)."""
    if "observations" not in tables:
        return []
    columns = {
        row["name"]
        for row in connection.execute("PRAGMA table_info(observations)")
    }
    if "evidence_origin" not in columns:
        return []
    rows = connection.execute(
        "SELECT evidence_origin AS origin, count(*) AS n FROM observations "
        "GROUP BY evidence_origin ORDER BY origin"
    ).fetchall()
    if not rows:
        return []
    return [
        "evidence origin: "
        + ", ".join(
            f"{row['origin'] if row['origin'] is not None else 'not recorded'} "
            f"-> {row['n']}"
            for row in rows
        ),
        "",
    ]


def _timestamp_lines(
    connection: sqlite3.Connection, table: str, column: str
) -> list[str]:
    """How many values of this column have each shape."""
    counts: dict[str, int] = {}
    for row in connection.execute(
        f"SELECT {column} AS value FROM {table}"
    ).fetchall():
        value = row["value"]
        shape = "NULL" if value is None else timestamp_shape(str(value))
        counts[shape] = counts.get(shape, 0) + 1
    return [
        f"    shape: {shape} -> {count}"
        for shape, count in sorted(counts.items())
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", help="path to the database file")
    arguments = parser.parse_args(argv)

    path = Path(arguments.path).expanduser()
    if not path.exists():
        print(f"no database at {path}", file=sys.stderr)
        return 1
    if not path.is_file():
        print(f"{path} is not a file", file=sys.stderr)
        return 1

    try:
        for line in describe(path):
            print(line)
    except sqlite3.DatabaseError as error:
        print(f"{path} could not be read as a database: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
