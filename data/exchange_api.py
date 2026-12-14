"""Binance public market data (no API key). Incremental, rate-limited, and stored under its own source.

Live candles are kept as a separate source ('Binance API'), so they never overwrite
historical files. Only CLOSED candles are stored.
"""
from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pandas as pd

from config.settings import PAIRS, TIMEFRAMES
from data.data_validator import validate
from data.database import Database

log = logging.getLogger(__name__)

BINANCE_KLINES = "https://api.binance.com/api/v3/klines"
INTERVALS = {"15m": "15m", "1H": "1h", "4H": "4h"}
SOURCE = "Binance API"
# First-sync history depth when nothing is stored yet. 4H goes back to 2017 (about 20 requests per pair);
# shorter timeframes are capped so the request count stays reasonable.
FIRST_SYNC_START = {"4H": datetime(2017, 8, 1)}
FIRST_SYNC_DAYS = {"1H": 365, "15m": 60}
PAGE_LIMIT = 1000             # Binance maximum per request


class RateLimitError(RuntimeError):
    pass


def default_http_get(url: str, timeout: float = 15.0) -> tuple[int, str]:
    req = urllib.request.Request(url, headers={"User-Agent": "crypto-workstation/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", errors="replace")


def fetch_page(symbol: str, timeframe: str, start_ms: int, http_get=default_http_get) -> list[list]:
    query = urllib.parse.urlencode({"symbol": symbol, "interval": INTERVALS[timeframe],
                                    "startTime": start_ms, "limit": PAGE_LIMIT})
    status, body = http_get(f"{BINANCE_KLINES}?{query}")
    if status in (418, 429):
        raise RateLimitError(f"Binance rate limit (HTTP {status}). Try again later.")
    if status != 200:
        raise RuntimeError(f"Binance returned HTTP {status}: {body[:200]}")
    return json.loads(body)


def fetch_since(symbol: str, timeframe: str, start: datetime, now: datetime,
                http_get=default_http_get, pause: float = 0.25, max_pages: int = 60) -> pd.DataFrame:
    tf = TIMEFRAMES[timeframe]
    cursor = int(start.replace(tzinfo=timezone.utc).timestamp() * 1000)
    rows: list[list] = []
    for _ in range(max_pages):
        page = fetch_page(symbol, timeframe, cursor, http_get)
        if not page:
            break
        rows.extend(page)
        last_open = page[-1][0]
        if len(page) < PAGE_LIMIT or last_open >= int(now.replace(tzinfo=timezone.utc).timestamp() * 1000):
            break
        cursor = last_open + int(tf.total_seconds() * 1000)
        time.sleep(pause)

    if not rows:
        return pd.DataFrame(columns=["ts", "open", "high", "low", "close", "volume"])
    df = pd.DataFrame(rows, columns=["open_time", "open", "high", "low", "close", "volume",
                                     "close_time", "quote_vol", "trades", "tb_base", "tb_quote", "ignore"])
    out = pd.DataFrame({
        "ts": pd.to_datetime(df["open_time"].astype("int64"), unit="ms"),   # UTC, naive
        "open": df["open"].astype(float), "high": df["high"].astype(float),
        "low": df["low"].astype(float), "close": df["close"].astype(float),
        "volume": df["volume"].astype(float),
    })
    return out.drop_duplicates("ts").sort_values("ts").reset_index(drop=True)


@dataclass
class SyncResult:
    pair: str
    timeframe: str
    status: str            # "OK", "No new closed candles", "Error"
    message: str
    new_candles: int = 0
    last_ts: str = ""


def _history_end(db: Database, pair: str, timeframe: str) -> datetime | None:
    """Latest candle in any non-live source for this pair/timeframe (e.g. your historical file)."""
    ends = [datetime.fromisoformat(r["end_ts"]) for r in db.list_datasets()
            if r["pair"] == pair and r["timeframe"] == timeframe and r["source"] != SOURCE and r["end_ts"]]
    return max(ends) if ends else None


def sync_pair(db: Database, pair: str, timeframe: str, now: datetime,
              http_get=default_http_get, pause: float = 0.25) -> SyncResult:
    existing = db.get_dataset(pair, timeframe, SOURCE)
    tf = TIMEFRAMES[timeframe]
    if existing is not None and existing["end_ts"]:
        start = datetime.fromisoformat(existing["end_ts"]) + tf
    else:
        # Continue from the end of stored history so the joined series has no gap.
        history_end = _history_end(db, pair, timeframe)
        if history_end:
            start = history_end + tf
        elif timeframe in FIRST_SYNC_START:
            start = FIRST_SYNC_START[timeframe]
        else:
            start = now - timedelta(days=FIRST_SYNC_DAYS[timeframe])
    try:
        raw = fetch_since(pair, timeframe, start, now, http_get=http_get, pause=pause)
    except RateLimitError as exc:
        return SyncResult(pair, timeframe, "Error", str(exc))
    except Exception as exc:   # network, DNS, timeout, bad JSON
        log.warning("Live sync failed for %s %s: %s", pair, timeframe, exc)
        return SyncResult(pair, timeframe, "Error", f"Could not reach Binance: {exc}")

    if raw.empty:
        return SyncResult(pair, timeframe, "No new closed candles", "Binance returned no new candles.")

    closed = raw[raw["ts"] + pd.Timedelta(tf) <= pd.Timestamp(now)]
    report = validate(closed, timeframe, now=now) if not closed.empty else None
    if report is None or report.rows_clean == 0:
        return SyncResult(pair, timeframe, "No new closed candles", "No closed candles in the response.")

    inserted, _ = db.write_candles(pair, timeframe, SOURCE, report.clean, mode="append")
    db.refresh_dataset(pair, timeframe, SOURCE, report.status, "UTC")
    last = report.clean["ts"].iloc[-1]
    if inserted == 0:
        return SyncResult(pair, timeframe, "No new closed candles", "Already up to date.", 0, str(last))
    return SyncResult(pair, timeframe, "OK", f"{inserted} new closed candle(s).", inserted, str(last))


def sync_all(db_path, now: datetime, pairs=None, timeframes=None, http_get=default_http_get,
             pause: float = 0.25) -> list[SyncResult]:
    db = Database(db_path)
    results: list[SyncResult] = []
    try:
        for pair in pairs or PAIRS:
            for tf in timeframes or list(TIMEFRAMES):
                results.append(sync_pair(db, pair, tf, now, http_get=http_get, pause=pause))
                time.sleep(pause)
    finally:
        db.close()
    return results
