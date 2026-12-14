"""Market structure: confirmed swing pivots, BOS / CHoCH, liquidity sweeps, S/R zones, RSI divergence.

Lookahead rule: a pivot at bar i needs L bars after it to be confirmed, so it becomes
usable only from bar i+L onwards. Every event at bar t uses only pivots confirmed by bar t-1
(or, for pivot creation, by bar t itself, usable from t+1).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


def confirmed_pivots(df: pd.DataFrame, L: int = 3) -> pd.DataFrame:
    """Columns: pivot_idx, confirm_idx, kind ('H' or 'L'), price."""
    h = df["high"].to_numpy()
    lo = df["low"].to_numpy()
    rows = []
    for i in range(L, len(df) - L):
        window_h = h[i - L:i + L + 1]
        if h[i] == window_h.max() and (window_h == h[i]).sum() == 1:
            rows.append((i, i + L, "H", h[i]))
        window_l = lo[i - L:i + L + 1]
        if lo[i] == window_l.min() and (window_l == lo[i]).sum() == 1:
            rows.append((i, i + L, "L", lo[i]))
    return pd.DataFrame(rows, columns=["pivot_idx", "confirm_idx", "kind", "price"]).sort_values("confirm_idx")


@dataclass
class StructureState:
    """Per-bar arrays describing structure, computed causally."""
    event: np.ndarray        # '', 'BOS_BULL', 'BOS_BEAR', 'CHOCH_BULL', 'CHOCH_BEAR'
    sweep: np.ndarray        # '', 'SWEEP_HIGH', 'SWEEP_LOW'
    trend: np.ndarray        # +1 bullish, -1 bearish, 0 undetermined
    last_high: np.ndarray    # last confirmed swing high price (NaN before any)
    last_low: np.ndarray     # last confirmed swing low price


def structure(df: pd.DataFrame, L: int = 3) -> StructureState:
    n = len(df)
    close = df["close"].to_numpy()
    high = df["high"].to_numpy()
    low = df["low"].to_numpy()
    piv = confirmed_pivots(df, L)
    by_confirm: dict[int, list[tuple[str, float]]] = {}
    for _, p in piv.iterrows():
        by_confirm.setdefault(int(p["confirm_idx"]), []).append((p["kind"], float(p["price"])))

    event = np.array([""] * n, dtype=object)
    sweep = np.array([""] * n, dtype=object)
    trend = np.zeros(n, dtype=int)
    last_high = np.full(n, np.nan)
    last_low = np.full(n, np.nan)

    sh = sl = None           # last confirmed swing high / low prices
    high_broken = low_broken = True   # a new swing is "unbroken" once confirmed
    current_trend = 0

    for t in range(n):
        # 1) breaks and sweeps against swings confirmed BEFORE bar t
        if sh is not None and not high_broken:
            if close[t] > sh:
                event[t] = "CHOCH_BULL" if current_trend == -1 else "BOS_BULL"
                current_trend = 1
                high_broken = True
            elif high[t] > sh:
                sweep[t] = "SWEEP_HIGH"
        if sl is not None and not low_broken:
            if close[t] < sl:
                event[t] = "CHOCH_BEAR" if current_trend == 1 else "BOS_BEAR"
                current_trend = -1
                low_broken = True
            elif low[t] < sl:
                sweep[t] = "SWEEP_LOW"

        # 2) swings confirmed AT bar t become usable from t+1
        for kind, price in by_confirm.get(t, []):
            if kind == "H":
                sh, high_broken = price, False
            else:
                sl, low_broken = price, False

        trend[t] = current_trend
        last_high[t] = sh if sh is not None else np.nan
        last_low[t] = sl if sl is not None else np.nan

    return StructureState(event=event, sweep=sweep, trend=trend, last_high=last_high, last_low=last_low)


def support_resistance(df: pd.DataFrame, L: int = 3, lookback_pivots: int = 40,
                       tolerance: float = 0.01, min_touches: int = 2) -> list[dict]:
    """Cluster recent confirmed pivots into zones. Uses only pivots confirmed by the last bar."""
    piv = confirmed_pivots(df, L).tail(lookback_pivots)
    prices = sorted(piv["price"].tolist())
    zones: list[list[float]] = []
    for p in prices:
        if zones and abs(p - np.mean(zones[-1])) / np.mean(zones[-1]) <= tolerance:
            zones[-1].append(p)
        else:
            zones.append([p])
    close = float(df["close"].iloc[-1])
    out = []
    for z in zones:
        if len(z) >= min_touches:
            level = float(np.mean(z))
            out.append({"level": level, "touches": len(z),
                        "type": "resistance" if level > close else "support"})
    return out


def rsi_divergence(df: pd.DataFrame, rsi_series: pd.Series, L: int = 3) -> str:
    """Compares the last two confirmed swing lows / highs with RSI at those bars.

    Returns 'BULLISH_DIVERGENCE', 'BEARISH_DIVERGENCE' or ''.
    """
    piv = confirmed_pivots(df, L)
    lows = piv[piv["kind"] == "L"].tail(2)
    highs = piv[piv["kind"] == "H"].tail(2)
    rsi_v = rsi_series.to_numpy()
    if len(lows) == 2:
        a, b = lows.iloc[0], lows.iloc[1]
        if b["price"] < a["price"] and rsi_v[int(b["pivot_idx"])] > rsi_v[int(a["pivot_idx"])]:
            return "BULLISH_DIVERGENCE"
    if len(highs) == 2:
        a, b = highs.iloc[0], highs.iloc[1]
        if b["price"] > a["price"] and rsi_v[int(b["pivot_idx"])] < rsi_v[int(a["pivot_idx"])]:
            return "BEARISH_DIVERGENCE"
    return ""
