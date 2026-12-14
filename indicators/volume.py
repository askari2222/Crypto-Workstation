"""Volume indicators: volume SMA, relative volume, OBV."""
from __future__ import annotations

import numpy as np
import pandas as pd


def volume_sma(v: pd.Series, n: int = 20) -> pd.Series:
    return v.rolling(n).mean()


def relative_volume(v: pd.Series, n: int = 20) -> pd.Series:
    return v / volume_sma(v, n).replace(0, np.nan)


def obv(df: pd.DataFrame) -> pd.Series:
    direction = np.sign(df["close"].diff()).fillna(0)
    return (direction * df["volume"]).cumsum()
