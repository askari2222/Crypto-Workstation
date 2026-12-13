"""Volatility indicators: Bollinger Bands, historical volatility, average candle range."""
from __future__ import annotations

import numpy as np
import pandas as pd


def bollinger(s: pd.Series, n: int = 20, k: float = 2.0) -> pd.DataFrame:
    mid = s.rolling(n).mean()
    std = s.rolling(n).std()
    return pd.DataFrame({"bb_mid": mid, "bb_upper": mid + k * std, "bb_lower": mid - k * std,
                         "bb_width": (2 * k * std) / mid}, index=s.index)


def historical_volatility(s: pd.Series, window: int = 20, periods_per_year: int = 365 * 6) -> pd.Series:
    """Annualised std of log returns. Default periods_per_year assumes 4H candles."""
    log_ret = np.log(s / s.shift(1))
    return log_ret.rolling(window).std() * np.sqrt(periods_per_year)


def avg_range_pct(df: pd.DataFrame, window: int = 20) -> pd.Series:
    return ((df["high"] - df["low"]) / df["close"]).rolling(window).mean()
