"""Compute every indicator for one candle table. Returns a single feature frame."""
from __future__ import annotations

import pandas as pd

from indicators import market_structure as ms
from indicators.momentum import macd, rsi, stoch_rsi
from indicators.trend import adx, atr, ema, supertrend
from indicators.volatility import avg_range_pct, bollinger, historical_volatility
from indicators.volume import obv, relative_volume, volume_sma


def compute_features(df: pd.DataFrame, cfg=None) -> pd.DataFrame:
    """df: columns ts, open, high, low, close, volume. Index is reset internally.

    Returns a copy of the candles with indicator columns. Rows at the start are NaN
    until each indicator warms up (roughly the first 200 bars for EMA200).
    """
    st_period = getattr(cfg, "supertrend_period", 10)
    st_mult = getattr(cfg, "supertrend_multiplier", 3.0)
    swing_L = getattr(cfg, "swing_lookback", 3)

    f = df.reset_index(drop=True).copy()
    c = f["close"]
    for n in (9, 20, 50, 100, 200):
        f[f"ema{n}"] = ema(c, n)
    f["atr14"] = atr(f, 14)
    f["atr_pct"] = f["atr14"] / c
    f["adx14"] = adx(f, 14)
    st = supertrend(f, st_period, st_mult)
    f = f.join(st)
    f["rsi14"] = rsi(c, 14)
    f = f.join(macd(c))
    f["stoch_rsi"] = stoch_rsi(c)
    f = f.join(bollinger(c))
    f["hist_vol"] = historical_volatility(c)
    f["range_pct"] = avg_range_pct(f)
    f["vol_sma20"] = volume_sma(f["volume"], 20)
    f["rel_vol"] = relative_volume(f["volume"], 20)
    f["obv"] = obv(f)

    s = ms.structure(f, swing_L)
    f["event"] = s.event
    f["sweep"] = s.sweep
    f["structure_trend"] = s.trend
    f["last_swing_high"] = s.last_high
    f["last_swing_low"] = s.last_low
    return f
