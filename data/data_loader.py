"""Read CSV, TSV, XLSX and XLS files and normalise them into a candle table.

The loader is responsible for *parsing*: finding columns, building UTC timestamps
and coercing numbers. It does not judge data quality; that is data_validator's job.
"""
from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

CANDLE_COLUMNS = ["ts", "open", "high", "low", "close", "volume"]
PRICE_FIELDS = ["open", "high", "low", "close", "volume"]

# Canonical field -> accepted header spellings (compared after normalisation).
ALIASES: dict[str, list[str]] = {
    "timestamp": ["timestamp", "datetime", "date time", "open time", "opentime", "time utc", "unix time"],
    "date": ["date", "day", "open date"],
    "time": ["time", "hour"],
    "open": ["open", "o", "open price"],
    "high": ["high", "h", "high price"],
    "low": ["low", "l", "low price"],
    "close": ["close", "c", "close price"],
    "volume": ["volume", "vol", "base volume"],
}

# Tried in this order; the first format that parses every row wins.
DATE_FORMATS = ["%m/%d/%Y", "%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%Y/%m/%d", "%d.%m.%Y"]
TIME_FORMATS = ["%H:%M:%S", "%H:%M"]


class ColumnMappingError(Exception):
    """Raised when required columns cannot be found. The GUI uses this to ask the user."""

    def __init__(self, missing: list[str], columns: list[str]):
        self.missing = missing
        self.columns = columns
        super().__init__(f"Could not detect required columns: {', '.join(missing)}")


@dataclass
class LoadResult:
    candles: pd.DataFrame                     # columns: ts (UTC, naive), open, high, low, close, volume
    file_name: str
    sha256: str
    rows_read: int
    mapping: dict[str, str]
    date_format: str
    unparseable_rows: int = 0
    source_timezone: str = "UTC"
    warnings: list[str] = field(default_factory=list)


def _normalise(name: object) -> str:
    return re.sub(r"[\s_\-]+", " ", str(name).strip().lower())


def detect_columns(columns: list[str], overrides: dict[str, str] | None = None) -> tuple[dict[str, str], list[str]]:
    """Map canonical fields to actual column names. Returns (mapping, missing_fields)."""
    overrides = overrides or {}
    lookup: dict[str, str] = {}
    for col in columns:
        lookup.setdefault(_normalise(col), col)

    mapping: dict[str, str] = {}
    for canonical, aliases in ALIASES.items():
        if canonical in overrides:
            mapping[canonical] = overrides[canonical]
            continue
        for alias in aliases:
            if alias in lookup:
                mapping[canonical] = lookup[alias]
                break

    missing = [f for f in PRICE_FIELDS if f not in mapping]
    has_timestamp = "timestamp" in mapping or ("date" in mapping and "time" in mapping)
    if not has_timestamp:
        missing.append("timestamp")
    return mapping, missing


def _read_table(raw: bytes) -> pd.DataFrame:
    head = raw[:8]
    if head.startswith(b"PK\x03\x04"):                 # xlsx/xlsm are zip archives
        df = pd.read_excel(io.BytesIO(raw), engine="openpyxl", sheet_name=0)
    elif head.startswith(b"\xd0\xcf\x11\xe0"):         # legacy xls (OLE2)
        df = pd.read_excel(io.BytesIO(raw), engine="xlrd", sheet_name=0)
    else:
        df = pd.read_csv(io.BytesIO(raw), sep=None, engine="python", dtype=str, keep_default_na=False)
    df.columns = [str(c).strip() for c in df.columns]
    # Drop blank lines (e.g. a trailing newline) so they are not reported as bad rows.
    df = df.replace(r"^\s*$", np.nan, regex=True).dropna(how="all").reset_index(drop=True)
    return df


def _parse_timestamps(df: pd.DataFrame, mapping: dict[str, str], date_format: str | None,
                      warnings: list[str]) -> tuple[pd.Series, str]:
    if "timestamp" in mapping:
        s = df[mapping["timestamp"]]
        if pd.api.types.is_datetime64_any_dtype(s):
            return pd.to_datetime(s), "datetime"
        numeric = pd.to_numeric(s, errors="coerce")
        if numeric.notna().mean() > 0.99:
            unit = "ms" if numeric.median() > 1e11 else "s"
            return pd.to_datetime(numeric, unit=unit, errors="coerce"), f"epoch-{unit}"
        text = s.astype(str).str.strip()
        if date_format:
            return pd.to_datetime(text, format=date_format, errors="coerce"), date_format
        warnings.append("Timestamp format was inferred by pandas. Check the coverage dates on the dataset summary.")
        return pd.to_datetime(text, errors="coerce"), "inferred"

    dcol, tcol = df[mapping["date"]], df[mapping["time"]]
    if pd.api.types.is_datetime64_any_dtype(dcol):
        date_text, candidates = dcol.dt.strftime("%Y-%m-%d"), ["%Y-%m-%d"]
    else:
        date_text = dcol.astype(str).str.strip()
        candidates = [date_format] if date_format else DATE_FORMATS
    combined = date_text + " " + tcol.astype(str).str.strip()

    results = []
    for dfmt in candidates:
        for tfmt in TIME_FORMATS:
            parsed = pd.to_datetime(combined, format=f"{dfmt} {tfmt}", errors="coerce")
            results.append((parsed.notna().mean(), dfmt, parsed))

    best_ok = max(r[0] for r in results)
    full_formats = {r[1] for r in results if r[0] == best_ok}
    if best_ok == 1.0 and {"%m/%d/%Y", "%d/%m/%Y"} <= full_formats:
        warnings.append("Date order is ambiguous (every day is 12 or less). Assumed MM/DD/YYYY. "
                        "Pass date_format='%d/%m/%Y' if the file is day-first.")
    ok, best_fmt, parsed = max(results, key=lambda r: r[0])
    return parsed, best_fmt


def _to_utc(ts: pd.Series, source_timezone: str) -> pd.Series:
    if source_timezone in ("", "UTC", None):
        return ts
    localized = ts.dt.tz_localize(source_timezone, ambiguous="NaT", nonexistent="NaT")
    return localized.dt.tz_convert("UTC").dt.tz_localize(None)


def load_candles_file(path: str | Path, overrides: dict[str, str] | None = None,
                      source_timezone: str = "UTC", date_format: str | None = None) -> LoadResult:
    """Parse one file into a candle table. Raises ColumnMappingError if columns are missing."""
    path = Path(path)
    raw = path.read_bytes()
    sha256 = hashlib.sha256(raw).hexdigest()
    df = _read_table(raw)

    mapping, missing = detect_columns(list(df.columns), overrides)
    if missing:
        raise ColumnMappingError(missing, list(df.columns))

    warnings: list[str] = []
    ts, fmt = _parse_timestamps(df, mapping, date_format, warnings)

    out = pd.DataFrame({"ts": ts})
    for name in PRICE_FIELDS:
        text = df[mapping[name]].astype(str).str.replace(",", "", regex=False).str.strip()
        out[name] = pd.to_numeric(text, errors="coerce")

    bad = out.isna().any(axis=1)
    unparseable = int(bad.sum())
    out = out.loc[~bad].copy()
    out["ts"] = _to_utc(out["ts"], source_timezone)
    out = out.sort_values("ts", kind="stable").reset_index(drop=True)

    return LoadResult(
        candles=out[CANDLE_COLUMNS],
        file_name=path.name,
        sha256=sha256,
        rows_read=len(df),
        mapping=mapping,
        date_format=fmt,
        unparseable_rows=unparseable,
        source_timezone=source_timezone or "UTC",
        warnings=warnings,
    )
