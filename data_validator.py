"""Dataset quality checks. Pure functions: no file or database access.

Rules applied, in order:
  1. Duplicate timestamps: keep the LAST occurrence, report the count.
  2. Invalid OHLC (any price <= 0, High below Open/Close/Low, Low above Open/Close/High): excluded.
  3. Negative volume: excluded. Zero volume: kept but reported.
  4. Interval inference, irregular intervals, and missing candles on the expected grid.
  5. Incomplete last candle (its period has not closed at validation time): reported.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import pandas as pd

from config.settings import TIMEFRAMES


@dataclass
class Gap:
    before: pd.Timestamp
    after: pd.Timestamp
    missing: int


@dataclass
class ValidationReport:
    timeframe: str
    rows_in: int
    rows_clean: int
    duplicate_timestamps: int
    invalid_ohlc: int
    negative_volume: int
    zero_volume: int
    inferred_interval: timedelta | None
    irregular_intervals: int
    missing_candles: int
    gaps: list[Gap]
    last_candle_incomplete: bool
    start: pd.Timestamp | None
    end: pd.Timestamp | None
    status: str                       # "OK" | "Warnings" | "Error"
    issues: list[str]
    clean: pd.DataFrame = field(repr=False, default=None)


def _fmt(delta: timedelta | None) -> str:
    if delta is None:
        return "n/a"
    hours = delta.total_seconds() / 3600
    return f"{hours:g}h"


def validate(df: pd.DataFrame, timeframe: str, now: datetime | None = None) -> ValidationReport:
    if timeframe not in TIMEFRAMES:
        raise ValueError(f"Unknown timeframe {timeframe!r}")
    expected = pd.Timedelta(TIMEFRAMES[timeframe])
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    issues: list[str] = []

    work = df.copy()
    rows_in = len(work)

    dup_mask = work["ts"].duplicated(keep="last")
    dup_count = int(dup_mask.sum())
    work = work.loc[~dup_mask].sort_values("ts", kind="stable")
    if dup_count:
        issues.append(f"{dup_count} duplicate timestamp(s) found; kept the last occurrence of each.")

    o, h, l, c = work["open"], work["high"], work["low"], work["close"]
    prices = work[["open", "high", "low", "close"]]
    bad_ohlc = (
        (prices <= 0).any(axis=1)
        | (h < pd.concat([o, c, l], axis=1).max(axis=1))
        | (l > pd.concat([o, c, h], axis=1).min(axis=1))
    )
    neg_volume = work["volume"] < 0
    invalid_ohlc = int(bad_ohlc.sum())
    negative_volume = int(neg_volume.sum())
    if invalid_ohlc:
        issues.append(f"{invalid_ohlc} candle(s) with invalid OHLC excluded.")
    if negative_volume:
        issues.append(f"{negative_volume} candle(s) with negative volume excluded.")

    clean = work.loc[~(bad_ohlc | neg_volume)].reset_index(drop=True)
    zero_volume = int((clean["volume"] == 0).sum())
    if zero_volume:
        issues.append(f"{zero_volume} candle(s) with zero volume kept; verify the source.")

    ts = clean["ts"]
    diffs = ts.diff().dropna()
    inferred = diffs.mode().iloc[0] if not diffs.empty else None
    if inferred is not None and inferred != expected:
        issues.append(f"Candle spacing is {_fmt(inferred.to_pytimedelta())} but the dataset is labelled {timeframe}.")

    irregular = int(((diffs % expected) != pd.Timedelta(0)).sum())
    if irregular:
        issues.append(f"{irregular} irregular interval(s) that do not fit the {timeframe} grid.")

    gaps: list[Gap] = []
    for idx in diffs[diffs > expected].index:
        step = diffs.loc[idx]
        missing_here = int(step // expected) - 1
        if missing_here > 0:
            gaps.append(Gap(before=ts.loc[idx - 1], after=ts.loc[idx], missing=missing_here))
    missing_total = sum(g.missing for g in gaps)
    if gaps:
        largest = max(gaps, key=lambda g: g.missing)
        issues.append(
            f"{missing_total} missing candle(s) across {len(gaps)} gap(s). "
            f"Largest: {largest.missing} candle(s) after {largest.before}."
        )

    last_incomplete = False
    if not clean.empty and clean["ts"].iloc[-1] + expected > now:
        last_incomplete = True
        issues.append(f"Last candle {clean['ts'].iloc[-1]} is incomplete at validation time. Do not treat its close as confirmed.")

    if clean.empty:
        status = "Error"
        issues.insert(0, "No valid candles remain after validation.")
    else:
        status = "Warnings" if issues else "OK"

    return ValidationReport(
        timeframe=timeframe,
        rows_in=rows_in,
        rows_clean=len(clean),
        duplicate_timestamps=dup_count,
        invalid_ohlc=invalid_ohlc,
        negative_volume=negative_volume,
        zero_volume=zero_volume,
        inferred_interval=inferred.to_pytimedelta() if inferred is not None else None,
        irregular_intervals=irregular,
        missing_candles=missing_total,
        gaps=gaps,
        last_candle_incomplete=last_incomplete,
        start=clean["ts"].iloc[0] if not clean.empty else None,
        end=clean["ts"].iloc[-1] if not clean.empty else None,
        status=status,
        issues=issues,
        clean=clean,
    )
