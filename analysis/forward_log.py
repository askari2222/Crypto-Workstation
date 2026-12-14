"""Forward test log: records each signal as it is made, then checks what happened later.

Why: history can be overfitted. The only honest test of the rules is whether signals made
today work on prices that come after them.

Each row is one pair's signal at one reference candle (ref_ts = open time of the last closed 4H candle).
The outcome uses the same definition as the probability model: the return from the close at ref_ts
to the close `horizon_bars` candles later, labelled UP / DOWN / SIDEWAYS with the same ATR band.
A row is evaluated only once its target candle exists, so nothing is judged before it is known.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

COLUMNS = ["pair", "ref_ts", "logged_at_utc", "decision", "reason", "horizon", "horizon_bars",
           "ref_price", "atr_pct", "p_up", "p_down", "p_sideways", "target_ts", "target_close",
           "realised_return", "outcome", "result", "signed_return", "evaluated_at_utc"]
HORIZON_BARS = {"4h": 1, "8h": 2, "12h": 3, "24h": 6}
BAR = pd.Timedelta("4h")


def load(path: Path) -> pd.DataFrame:
    if path.exists() and path.stat().st_size > 0:
        return pd.read_csv(path, dtype={"pair": str, "decision": str})
    return pd.DataFrame(columns=COLUMNS)


def save(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.reindex(columns=COLUMNS).to_csv(path, index=False)


def add_signals(df: pd.DataFrame, rows: list[dict], logged_at: datetime) -> pd.DataFrame:
    """Append new signals. A pair already logged for the same reference candle is not added twice."""
    if not rows:
        return df
    new = pd.DataFrame(rows)
    new["logged_at_utc"] = logged_at.strftime("%Y-%m-%d %H:%M:%SZ")
    key = lambda d: d["pair"].astype(str) + "|" + d["ref_ts"].astype(str)
    if not df.empty:
        new = new[~key(new).isin(set(key(df)))]
    return pd.concat([df, new], ignore_index=True) if not new.empty else df


def evaluate(df: pd.DataFrame, candles: dict[str, pd.DataFrame], now: datetime, band_k: float) -> pd.DataFrame:
    """Fill in outcomes for rows whose target candle is now closed. candles: pair -> closed 4H candles."""
    if df.empty:
        return df
    df = df.copy()
    for idx, row in df[df["outcome"].isna()].iterrows():
        cdf = candles.get(row["pair"])
        if cdf is None or cdf.empty:
            continue
        ref = pd.Timestamp(row["ref_ts"])
        target = ref + BAR * int(row["horizon_bars"])
        hit = cdf.loc[cdf["ts"] == target]
        if hit.empty:
            continue
        ref_close = cdf.loc[cdf["ts"] == ref, "close"]
        ref_price = float(ref_close.iloc[0]) if not ref_close.empty else float(row["ref_price"])
        target_close = float(hit["close"].iloc[0])
        ret = target_close / ref_price - 1
        band = band_k * float(row["atr_pct"])
        label = "UP" if ret > band else ("DOWN" if ret < -band else "SIDEWAYS")
        decision = row["decision"]
        if decision == "LONG BIAS":
            result = {"UP": "HIT", "DOWN": "MISS", "SIDEWAYS": "FLAT"}[label]
            signed = ret
        elif decision == "SHORT BIAS":
            result = {"DOWN": "HIT", "UP": "MISS", "SIDEWAYS": "FLAT"}[label]
            signed = -ret
        else:
            result, signed = "NO SIGNAL", np.nan
        df.at[idx, "target_ts"] = str(target)
        df.at[idx, "target_close"] = target_close
        df.at[idx, "realised_return"] = ret
        df.at[idx, "outcome"] = label
        df.at[idx, "result"] = result
        df.at[idx, "signed_return"] = signed
        df.at[idx, "evaluated_at_utc"] = now.strftime("%Y-%m-%d %H:%M:%SZ")
    return df


def _side_stats(sub: pd.DataFrame) -> dict:
    hits = int((sub["result"] == "HIT").sum())
    misses = int((sub["result"] == "MISS").sum())
    flats = int((sub["result"] == "FLAT").sum())
    decided = hits + misses
    return {
        "n": int(len(sub)), "hits": hits, "misses": misses, "flat": flats,
        "hit_rate": round(hits / decided, 3) if decided else None,
        "mean_signed_return": round(float(sub["signed_return"].mean()), 5) if len(sub) else None,
        "total_signed_return": round(float(sub["signed_return"].sum()), 5) if len(sub) else 0.0,
    }


def track_record(df: pd.DataFrame, recent_count: int = 10) -> dict:
    """Plain-text headline and recent results for the phone app."""
    done = df[df["outcome"].notna()]
    directional = done[done["decision"].isin(["LONG BIAS", "SHORT BIAS"])]
    lines = []
    for side in ("LONG BIAS", "SHORT BIAS"):
        st = _side_stats(directional[directional["decision"] == side])
        name = "LONG" if side == "LONG BIAS" else "SHORT"
        if st["n"] == 0:
            lines.append(f"{name}: no evaluated signals yet.")
        else:
            rate = f"{st['hit_rate']:.0%}" if st["hit_rate"] is not None else "n/a"
            avg = f"{st['mean_signed_return']:+.2%}" if st["mean_signed_return"] is not None else "n/a"
            lines.append(f"{name}: {st['n']} signals, {rate} hit rate ({st['hits']} hit, "
                         f"{st['misses']} miss, {st['flat']} flat). Average return in direction: {avg}.")
    headline = " ".join(lines) if lines else "No evaluated signals yet."
    recent = directional.sort_values("ref_ts", ascending=False).head(recent_count)
    recent_lines = [
        f"{r['ref_ts'][:16]}  {r['pair']}  {'LONG' if r['decision'] == 'LONG BIAS' else 'SHORT'}  "
        f"{r['result']}  ({r['signed_return']:+.2%})"
        for _, r in recent.iterrows()
    ]
    return {"headline": headline, "recent": recent_lines,
            "note": "Each signal is judged over the 12-hour horizon. Flat moves are neither hits nor misses."}


def summary(df: pd.DataFrame) -> dict:
    """Plain numbers. Compares LONG and SHORT signals with the base rate of all evaluated bars."""
    done = df[df["outcome"].notna()]
    out = {"logged": int(len(df)), "evaluated": int(len(done)), "pending": int(len(df) - len(done))}
    if done.empty:
        out["note"] = "No outcomes yet. Results appear once the forecast horizon has passed."
        return out
    base_up = float((done["outcome"] == "UP").mean())
    base_dn = float((done["outcome"] == "DOWN").mean())
    out["base_rate"] = {"UP": round(base_up, 3), "DOWN": round(base_dn, 3)}
    for decision in ("LONG BIAS", "SHORT BIAS"):
        out[decision] = _side_stats(done[done["decision"] == decision])
    wait = done[done["decision"] == "WAIT"]
    out["WAIT"] = {"n": int(len(wait))}
    out["note"] = ("A LONG or SHORT signal is only useful if its hit rate is clearly above the base rate, "
                   "over enough signals, and its mean signed return is positive after costs.")
    return out
