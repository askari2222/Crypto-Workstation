"""One import, end to end: load -> validate -> preserve the original -> store -> record provenance."""
from __future__ import annotations

import logging
import re
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from config.settings import DEFAULT_SOURCE, PAIRS, TIMEFRAMES, UPLOADS_DIR
from data.data_loader import LoadResult, load_candles_file
from data.data_validator import ValidationReport, validate
from data.database import Database

log = logging.getLogger(__name__)


@dataclass
class ImportSummary:
    file_name: str
    pair: str
    timeframe: str
    source: str
    mode: str
    duplicate: bool = False
    load: LoadResult | None = None
    report: ValidationReport | None = None
    inserted: int = 0
    skipped_existing: int = 0
    stored_path: Path | None = None
    message: str = ""


def preserve_original(src: Path, sha256: str, pair: str, timeframe: str, source: str,
                      uploads_dir: Path = UPLOADS_DIR) -> Path:
    """Keep an untouched copy of the uploaded file. Never overwrites an existing copy."""
    safe_source = re.sub(r"[^A-Za-z0-9_-]+", "_", source)
    dest_dir = Path(uploads_dir) / pair / timeframe / safe_source
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = dest_dir / f"{stamp}_{sha256[:12]}_{src.name}"
    if not dest.exists():
        shutil.copy2(src, dest)
    return dest


def import_dataset(
    db: Database,
    file_path: str | Path,
    pair: str,
    timeframe: str,
    source: str = DEFAULT_SOURCE,
    mode: str = "append",
    overrides: dict[str, str] | None = None,
    source_timezone: str = "UTC",
    date_format: str | None = None,
    uploads_dir: Path = UPLOADS_DIR,
    now: datetime | None = None,
    allow_unknown_pair: bool = False,
) -> ImportSummary:
    path = Path(file_path)
    source = (source or "").strip()
    if not source:
        raise ValueError("A source name is required, for example 'Binance'.")
    if pair not in PAIRS and not allow_unknown_pair:
        raise ValueError(f"{pair} is not a configured pair.")
    if timeframe not in TIMEFRAMES:
        raise ValueError(f"Unknown timeframe {timeframe!r}.")
    if mode not in ("append", "replace"):
        raise ValueError("mode must be 'append' or 'replace'.")

    load = load_candles_file(path, overrides=overrides, source_timezone=source_timezone, date_format=date_format)
    summary = ImportSummary(file_name=path.name, pair=pair, timeframe=timeframe,
                            source=source, mode=mode, load=load)

    existing = db.get_dataset(pair, timeframe, source)
    if existing is not None and existing["source_timezone"] != source_timezone and mode == "append":
        raise ValueError(
            f"Existing {pair} {timeframe} data from {source} uses timezone "
            f"{existing['source_timezone']}. Use mode 'replace' to change it."
        )

    if mode == "append" and db.has_file(pair, timeframe, source, load.sha256):
        summary.duplicate = True
        summary.message = "Identical file already imported. Nothing changed."
        return summary

    report = validate(load.candles, timeframe, now=now)
    summary.report = report
    if report.rows_clean == 0:
        raise ValueError("The file has no valid candles. The existing dataset was left unchanged.")

    summary.stored_path = preserve_original(path, load.sha256, pair, timeframe, source, uploads_dir)
    inserted, skipped = db.write_candles(pair, timeframe, source, report.clean, mode)
    summary.inserted, summary.skipped_existing = inserted, skipped
    db.record_file(pair, timeframe, source, path.name, str(summary.stored_path), load.sha256,
                   mode, load.rows_read, report.rows_clean, inserted, skipped)
    db.refresh_dataset(pair, timeframe, source, report.status, source_timezone)

    summary.message = f"{mode}: {inserted} candle(s) stored, {skipped} already present."
    log.info("Imported %s into %s %s (%s): %s", path.name, pair, timeframe, source, summary.message)
    return summary
