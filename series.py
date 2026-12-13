"""Build one continuous series per pair and timeframe, from every stored source.

Sources are joined by timestamp. Where two sources have the same candle, the source with the
longer history wins (normally your historical file), so the newest candles from the live
sync extend the history rather than replacing it. The Series records which sources were used.
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from config.settings import TIMEFRAMES


@dataclass
class Series:
    pair: str
    timeframe: str
    source: str                 # e.g. "Binance + Binance API"
    df: pd.DataFrame            # closed candles only, continuous
    end_ts: pd.Timestamp        # last closed candle open time
    dropped_incomplete: bool
    data_status: str            # worst validation status among the sources used


def best_series(db, pair: str, timeframe: str, now) -> Series | None:
    rows = [r for r in db.list_datasets() if r["pair"] == pair and r["timeframe"] == timeframe]
    if not rows:
        return None
    rows.sort(key=lambda r: r["rows"], reverse=True)          # longest history first: wins on overlap
    frames = []
    for r in rows:
        df = db.load_candles(pair, timeframe, r["source"])
        if not df.empty:
            df = df.assign(_src=r["source"])
            frames.append(df)
    if not frames:
        return None
    merged = pd.concat(frames, ignore_index=True)
    merged = merged.drop_duplicates("ts", keep="first").sort_values("ts").reset_index(drop=True)

    period = pd.Timedelta(TIMEFRAMES[timeframe])
    closed = merged[merged["ts"] + period <= pd.Timestamp(now)].reset_index(drop=True)
    if closed.empty:
        return None
    used = [r["source"] for r in rows if (merged["_src"] == r["source"]).any()]
    statuses = [r["status"] for r in rows]
    worst = "Error" if "Error" in statuses else ("Warnings" if "Warnings" in statuses else "OK")
    return Series(
        pair=pair, timeframe=timeframe, source=" + ".join(used),
        df=closed.drop(columns=["_src"]), end_ts=closed["ts"].iloc[-1],
        dropped_incomplete=len(closed) < len(merged), data_status=worst,
    )
