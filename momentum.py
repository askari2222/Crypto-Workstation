"""Momentum indicators: RSI (Wilder), MACD, Stochastic RSI."""
from __future__ import annotations

import numpy as np
import pandas as pd

from indicators.trend import ema


def rsi(s: pd.Series, n: int = 14) -> pd.Series:
    delta = s.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    out = 100 - 100 / (1 + rs)
    return out.mask(loss == 0, 100.0)


def macd(s: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    line = ema(s, fast) - ema(s, slow)
    sig = ema(line, signal)
    return pd.DataFrame({"macd": line, "macd_signal": sig, "macd_hist": line - sig}, index=s.index)


def stoch_rsi(s: pd.Series, rsi_n: int = 14, stoch_n: int = 14, k_smooth: int = 3) -> pd.Series:
    r = rsi(s, rsi_n)
    lo = r.rolling(stoch_n).min()
    hi = r.rolling(stoch_n).max()
    raw = (r - lo) / (hi - lo).replace(0, np.nan) * 100
    return raw.rolling(k_smooth).mean()
