"""Eigene SQLite-Datei für Viertelstundenwerte und Tagessummen."""

from __future__ import annotations

from datetime import date
import json
import sqlite3
import threading
from typing import Any
import zlib


class Store:
    """Alle Methoden blockieren und laufen im Executor."""

    def __init__(self, path: str) -> None:
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        with self._lock, self._db:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS raw(ds TEXT, day TEXT, data BLOB,"
                " PRIMARY KEY(ds, day)) WITHOUT ROWID"
            )
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS daily(day TEXT PRIMARY KEY, data TEXT)"
            )
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT)"
            )

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def get_raw(self, ds: str, day: date) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT data FROM raw WHERE ds=? AND day=?", (ds, day.isoformat())
            ).fetchone()
        return json.loads(zlib.decompress(row[0])) if row else None

    def get_raw_day(self, day: date) -> dict[str, dict[str, Any]]:
        """Alle Datensätze eines Tages."""
        with self._lock:
            rows = self._db.execute(
                "SELECT ds, data FROM raw WHERE day=?", (day.isoformat(),)
            ).fetchall()
        return {ds: json.loads(zlib.decompress(data)) for ds, data in rows}

    def put_raw(self, ds: str, days: dict[date, dict[str, Any]]) -> None:
        rows = [
            (
                ds,
                d.isoformat(),
                zlib.compress(json.dumps(r, separators=(",", ":")).encode()),
            )
            for d, r in days.items()
        ]
        with self._lock, self._db:
            self._db.executemany("INSERT OR REPLACE INTO raw VALUES(?,?,?)", rows)

    def raw_days(self, ds: str) -> list[date]:
        with self._lock:
            rows = self._db.execute(
                "SELECT day FROM raw WHERE ds=? ORDER BY day", (ds,)
            ).fetchall()
        return [date.fromisoformat(r[0]) for r in rows]

    def load_daily(self) -> dict[date, dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT day, data FROM daily ORDER BY day").fetchall()
        return {date.fromisoformat(d): json.loads(v) for d, v in rows}

    def put_daily(self, rows: dict[date, dict[str, Any]]) -> None:
        with self._lock, self._db:
            self._db.executemany(
                "INSERT OR REPLACE INTO daily VALUES(?,?)",
                [
                    (d.isoformat(), json.dumps(r, separators=(",", ":")))
                    for d, r in rows.items()
                ],
            )

    def get_meta(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self._db.execute(
                "SELECT value FROM meta WHERE key=?", (key,)
            ).fetchone()
        return json.loads(row[0]) if row else default

    def set_meta(self, key: str, value: Any) -> None:
        with self._lock, self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO meta VALUES(?,?)", (key, json.dumps(value))
            )
