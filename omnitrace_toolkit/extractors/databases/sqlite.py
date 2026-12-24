"""Read-only SQLite database inspection on a temporary snapshot copy."""

from __future__ import annotations

import shutil
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

from omnitrace_toolkit.core.utils import json_safe
from omnitrace_toolkit.extractors.base import BaseExtractor, ExtractionContext, ModuleResult


def _quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _open_snapshot(path: Path, use_copy: bool = True) -> tuple[sqlite3.Connection, tempfile.TemporaryDirectory | None, dict[str, Any]]:
    """Open the database without modifying the original file."""
    info: dict[str, Any] = {"opened_from": "snapshot_copy" if use_copy else "read_only_uri", "wal_included": False}
    if not use_copy:
        uri = path.resolve().as_uri() + "?mode=ro&immutable=1"
        connection = sqlite3.connect(uri, uri=True, timeout=5)
        return connection, None, info
    temp_dir = tempfile.TemporaryDirectory(prefix="omnitrace_sqlite_")
    root = Path(temp_dir.name)
    copy_path = root / "snapshot.sqlite"
    shutil.copyfile(path, copy_path)
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(path) + suffix)
        if sidecar.exists():
            shutil.copyfile(sidecar, Path(str(copy_path) + suffix))
            if suffix == "-wal":
                info["wal_included"] = True
    connection = sqlite3.connect(str(copy_path), timeout=5)
    return connection, temp_dir, info


def _row_to_dict(cursor: sqlite3.Cursor, row: tuple[Any, ...]) -> dict[str, Any]:
    return {description[0]: json_safe(value) for description, value in zip(cursor.description or [], row)}


class SqliteExtractor(BaseExtractor):
    name = "sqlite"
    display_name = "SQLite Database Explorer"
    category = "database"
    provenance = "embedded"
    description = "Schema, tables, views, triggers, indexes, row counts and bounded row samples from a snapshot copy."
    steps = ("sqlite", "database", "metadata", "tables", "schema")

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result(provenance="embedded")
        max_tables = int(context.option("sqlite_max_tables", 200) or 200)
        sample_rows = int(context.option("sqlite_sample_rows", 20) or 20)
        max_cols = int(context.option("sqlite_max_columns", 100) or 100)
        use_copy = bool(context.option("sqlite_use_temp_copy", True))
        try:
            connection, temp_dir, open_info = _open_snapshot(context.path, use_copy=use_copy)
        except sqlite3.DatabaseError as exc:
            raise RuntimeError(f"Unable to open SQLite database: {exc}") from exc
        tables: list[dict[str, Any]] = []
        views: list[dict[str, Any]] = []
        triggers: list[dict[str, Any]] = []
        indexes: list[dict[str, Any]] = []
        warnings: list[str] = []
        pragma: dict[str, Any] = {}
        integrity: dict[str, Any] = {}
        table_count_total = 0
        total_rows: int | None = 0
        try:
            connection.row_factory = None
            cursor = connection.cursor()
            for name in ("page_size", "page_count", "freelist_count", "encoding", "user_version", "application_id", "schema_version", "journal_mode", "auto_vacuum"):
                try:
                    row = cursor.execute(f"PRAGMA {name}").fetchone()
                    pragma[name] = json_safe(row[0]) if row else None
                except sqlite3.DatabaseError:
                    pragma[name] = None
            try:
                integrity_row = cursor.execute("PRAGMA quick_check(1)").fetchone()
                integrity = {"quick_check": str(integrity_row[0]) if integrity_row else "unknown", "ok": bool(integrity_row and str(integrity_row[0]).lower() == "ok")}
                if not integrity["ok"]:
                    result.warn(f"SQLite quick_check reported an issue: {integrity['quick_check']}")
            except sqlite3.DatabaseError as exc:
                integrity = {"quick_check": f"unavailable: {exc}", "ok": None}
                result.warn(f"SQLite integrity check could not run: {exc}")

            master = cursor.execute(
                "SELECT type, name, tbl_name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
            ).fetchall()
            table_entries = [row for row in master if row[0] == "table"]
            table_count_total = len(table_entries)
            for obj_type, name, tbl_name, sql in master:
                if obj_type == "view":
                    views.append({"name": name, "sql": sql})
                elif obj_type == "trigger":
                    triggers.append({"name": name, "table": tbl_name, "sql": sql})
                elif obj_type == "index":
                    indexes.append({"name": name, "table": tbl_name, "sql": sql})

            for _type, name, tbl_name, sql in table_entries[:max_tables]:
                entry: dict[str, Any] = {"name": name, "sql": sql, "columns": [], "row_count": None, "sample_rows": [], "sample_columns": []}
                quoted = _quote_identifier(name)
                try:
                    columns = cursor.execute(f"PRAGMA table_info({quoted})").fetchall()
                    entry["columns"] = [
                        {
                            "cid": col[0],
                            "name": col[1],
                            "type": col[2] or "",
                            "not_null": bool(col[3]),
                            "default": json_safe(col[4]),
                            "primary_key": bool(col[5]),
                        }
                        for col in columns[:max_cols]
                    ]
                    entry["column_count"] = len(columns)
                    try:
                        count_row = cursor.execute(f"SELECT COUNT(*) FROM {quoted}").fetchone()
                        entry["row_count"] = int(count_row[0]) if count_row else None
                        if entry["row_count"] is not None and total_rows is not None:
                            total_rows += entry["row_count"]
                    except sqlite3.DatabaseError as exc:
                        entry["row_count_error"] = str(exc)
                        total_rows = None
                    sample_cursor = connection.execute(f"SELECT * FROM {quoted} LIMIT ?", (max(0, sample_rows),))
                    sample_cols = [d[0] for d in (sample_cursor.description or [])][:max_cols]
                    entry["sample_columns"] = sample_cols
                    entry["sample_rows"] = [
                        {col: json_safe(row[idx]) for idx, col in enumerate(sample_cols) if idx < len(row)}
                        for row in sample_cursor.fetchall()
                    ]
                    entry["sample_truncated"] = entry["row_count"] is not None and entry["row_count"] > len(entry["sample_rows"])
                    entry["without_rowid"] = bool(sql and "WITHOUT ROWID" in sql.upper())
                    entry["is_virtual"] = bool(sql and sql.lstrip().upper().startswith("CREATE VIRTUAL TABLE"))
                except sqlite3.DatabaseError as exc:
                    entry["error"] = str(exc)
                    result.warn(f"Table {name!r} could not be fully inspected: {exc}")
                tables.append(entry)

            if table_count_total > max_tables:
                result.warn(f"Database has {table_count_total} tables; only the first {max_tables} were inspected.")
            if any(t.get("is_virtual") for t in tables):
                result.warn("Virtual tables are listed; their module code was not loaded beyond SQLite's built-in query handling.")
        except sqlite3.DatabaseError as exc:
            raise RuntimeError(f"SQLite inspection failed: {exc}") from exc
        finally:
            try:
                connection.close()
            except Exception:  # noqa: BLE001
                pass
            if temp_dir is not None:
                temp_dir.cleanup()

        page_size = pragma.get("page_size") or 0
        page_count = pragma.get("page_count") or 0
        data: dict[str, Any] = {
            "sqlite_version": sqlite3.sqlite_version,
            "pragma": pragma,
            "integrity": integrity,
            "tables": tables,
            "views": views,
            "triggers": triggers,
            "indexes": indexes,
            "table_count_total": table_count_total,
            "tables_inspected": len(tables),
            "view_count": len(views),
            "trigger_count": len(triggers),
            "index_count": len(indexes),
            "total_rows": total_rows,
            "database_size_estimate_bytes": page_size * page_count if page_size and page_count else None,
            "snapshot": open_info,
            "note": "The original database file was never written. Schema objects and rows were read from a temporary snapshot copy.",
        }
        result.data = data
        result.metadata = {
            "database_format": "SQLite 3",
            "table_count": table_count_total,
            "view_count": len(views),
            "trigger_count": len(triggers),
            "index_count": len(indexes),
            "total_rows": total_rows,
            "sqlite_integrity": integrity.get("quick_check"),
        }
        if not table_entries:
            result.warn("Database contains no user tables.")
        return result
