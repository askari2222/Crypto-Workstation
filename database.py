"""SQLite persistence: one active dataset per (pair, timeframe, source), plus file provenance."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from config.settings import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS datasets (
    pair            TEXT NOT NULL,
    timeframe       TEXT NOT NULL,
    source          TEXT NOT NULL,
    source_timezone TEXT NOT NULL,
    rows            INTEGER NOT NULL DEFAULT 0,
    start_ts        TEXT,
    end_ts          TEXT,
    status          TEXT,
    updated_at      TEXT NOT NULL,
    PRIMARY KEY (pair, timeframe, source)
);
CREATE TABLE IF NOT EXISTS candles (
    pair      TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    source    TEXT NOT NULL,
    ts        TEXT NOT NULL,           -- 'YYYY-MM-DD HH:MM:SS', UTC
    open      REAL NOT NULL,
    high      REAL NOT NULL,
    low       REAL NOT NULL,
    close     REAL NOT NULL,
    volume    REAL NOT NULL,
    PRIMARY KEY (pair, timeframe, source, ts)
);
CREATE TABLE IF NOT EXISTS dataset_files (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    pair        TEXT NOT NULL,
    timeframe   TEXT NOT NULL,
    source      TEXT NOT NULL,
    file_name   TEXT NOT NULL,
    stored_path TEXT NOT NULL,
    sha256      TEXT NOT NULL,
    mode        TEXT NOT NULL,
    rows_read   INTEGER,
    rows_clean  INTEGER,
    inserted    INTEGER,
    skipped     INTEGER,
    imported_at TEXT NOT NULL,
    UNIQUE (pair, timeframe, source, sha256)
);
"""

TS_FORMAT = "%Y-%m-%d %H:%M:%S"
INSERT_SQL = "INSERT INTO candles (pair, timeframe, source, ts, open, high, low, close, volume) VALUES (?,?,?,?,?,?,?,?,?)"
INSERT_IGNORE_SQL = INSERT_SQL.replace("INSERT INTO", "INSERT OR IGNORE INTO")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")


class Database:
    def __init__(self, path: str | Path = DB_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    def get_dataset(self, pair: str, timeframe: str, source: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM datasets WHERE pair=? AND timeframe=? AND source=?", (pair, timeframe, source)
        ).fetchone()

    def has_file(self, pair: str, timeframe: str, source: str, sha256: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM dataset_files WHERE pair=? AND timeframe=? AND source=? AND sha256=?",
            (pair, timeframe, source, sha256),
        ).fetchone()
        return row is not None

    def write_candles(self, pair: str, timeframe: str, source: str, candles: pd.DataFrame,
                      mode: str) -> tuple[int, int]:
        """Returns (inserted, skipped). 'replace' clears the series first; 'append' keeps existing candles."""
        key = (pair, timeframe, source)
        stamps = candles["ts"].dt.strftime(TS_FORMAT)
        rows = [
            (*key, ts, float(o), float(h), float(l), float(c), float(v))
            for ts, o, h, l, c, v in zip(stamps, candles["open"], candles["high"],
                                         candles["low"], candles["close"], candles["volume"])
        ]
        with self.conn:
            if mode == "replace":
                self.conn.execute("DELETE FROM candles WHERE pair=? AND timeframe=? AND source=?", key)
                self.conn.executemany(INSERT_SQL, rows)
                return len(rows), 0
            before = self.conn.total_changes
            self.conn.executemany(INSERT_IGNORE_SQL, rows)
            inserted = self.conn.total_changes - before
            return inserted, len(rows) - inserted

    def refresh_dataset(self, pair: str, timeframe: str, source: str, status: str, source_timezone: str) -> None:
        stats = self.conn.execute(
            "SELECT COUNT(*) AS n, MIN(ts) AS s, MAX(ts) AS e FROM candles WHERE pair=? AND timeframe=? AND source=?",
            (pair, timeframe, source),
        ).fetchone()
        with self.conn:
            self.conn.execute(
                """INSERT INTO datasets (pair, timeframe, source, source_timezone, rows, start_ts, end_ts, status, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?)
                   ON CONFLICT (pair, timeframe, source) DO UPDATE SET
                       source_timezone=excluded.source_timezone, rows=excluded.rows,
                       start_ts=excluded.start_ts, end_ts=excluded.end_ts,
                       status=excluded.status, updated_at=excluded.updated_at""",
                (pair, timeframe, source, source_timezone, stats["n"], stats["s"], stats["e"], status, _now()),
            )

    def record_file(self, pair: str, timeframe: str, source: str, file_name: str, stored_path: str,
                    sha256: str, mode: str, rows_read: int, rows_clean: int, inserted: int, skipped: int) -> None:
        with self.conn:
            self.conn.execute(
                """INSERT INTO dataset_files (pair, timeframe, source, file_name, stored_path, sha256, mode,
                                              rows_read, rows_clean, inserted, skipped, imported_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT (pair, timeframe, source, sha256) DO UPDATE SET
                       mode=excluded.mode, rows_read=excluded.rows_read, rows_clean=excluded.rows_clean,
                       inserted=excluded.inserted, skipped=excluded.skipped, imported_at=excluded.imported_at""",
                (pair, timeframe, source, file_name, stored_path, sha256, mode,
                 rows_read, rows_clean, inserted, skipped, _now()),
            )

    def list_datasets(self) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM datasets WHERE rows > 0 ORDER BY pair, timeframe, source"
        ).fetchall()

    def health_matrix(self, pairs: list[str], timeframes: list[str]) -> dict[str, dict]:
        """Per pair: a cell for each timeframe, plus an overall data_status.

        data_status is 'Ready' (all timeframes loaded), 'Partial' (some loaded) or 'Missing' (none).
        """
        loaded: dict[tuple[str, str], list[sqlite3.Row]] = {}
        for row in self.list_datasets():
            loaded.setdefault((row["pair"], row["timeframe"]), []).append(row)

        matrix: dict[str, dict] = {}
        for pair in pairs:
            cells, found, latest, warnings = {}, 0, None, 0
            for tf in timeframes:
                rows = loaded.get((pair, tf), [])
                cells[tf] = {
                    "status": "Loaded" if rows else "Missing",
                    "sources": [r["source"] for r in rows],
                    "end_ts": max((r["end_ts"] for r in rows), default=None),
                    "dataset_status": rows[0]["status"] if rows else None,
                }
                if rows:
                    found += 1
                    if cells[tf]["end_ts"] and (latest is None or cells[tf]["end_ts"] > latest):
                        latest = cells[tf]["end_ts"]
                    warnings += sum(1 for r in rows if r["status"] != "OK")
            if found == len(timeframes):
                data_status = "Ready"
            elif found:
                data_status = "Partial"
            else:
                data_status = "Missing"
            matrix[pair] = {"cells": cells, "data_status": data_status,
                            "latest_ts": latest, "warnings": warnings}
        return matrix

    def load_candles(self, pair: str, timeframe: str, source: str) -> pd.DataFrame:
        rows = self.conn.execute(
            "SELECT ts, open, high, low, close, volume FROM candles WHERE pair=? AND timeframe=? AND source=? ORDER BY ts",
            (pair, timeframe, source),
        ).fetchall()
        df = pd.DataFrame([tuple(r) for r in rows], columns=["ts", "open", "high", "low", "close", "volume"])
        df["ts"] = pd.to_datetime(df["ts"])
        return df
