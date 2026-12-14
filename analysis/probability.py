"""Historical comparable-setup probability engine.

Method (transparent, no fitted black box):
  1. Every closed bar is described by a discrete state key built only from indicators
     known at that bar: EMA20 vs EMA50, Supertrend direction, RSI bucket, MACD histogram sign,
     relative-volume bucket, and ADX trending/ranging.
  2. For each horizon h, the outcome of bar t is the return from close[t] to close[t+h].
     It is labelled UP, DOWN or SIDEWAYS using a band of k * ATR% of bar t.
  3. The probability for the current state is the frequency of each label among past bars
     with the same key (Laplace smoothed). Only bars whose outcome is already known are used.
  4. Out-of-sample calibration: the probability table is built on the first train_fraction of
     history and tested on the rest. The result is compared with always predicting the most
     common outcome.

These are historical conditional frequencies. They are not guarantees and not trade results.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

HORIZONS = {"4h": 1, "8h": 2, "12h": 3, "24h": 6}   # in 4H bars
LABELS = ("UP", "DOWN", "SIDEWAYS")
WARMUP = 200


@dataclass
class Forecast:
    horizon: str
    n: int
    status: str                       # "OK" or "INSUFFICIENT DATA"
    p_up: float = float("nan")
    p_down: float = float("nan")
    p_sideways: float = float("nan")
    p_up_ci: tuple = (float("nan"), float("nan"))
    expected_return: float = float("nan")
    median_return: float = float("nan")
    expected_up_move: float = float("nan")     # mean return of UP outcomes
    expected_down_move: float = float("nan")   # mean absolute return of DOWN outcomes
    oos_accuracy: float = float("nan")
    oos_baseline: float = float("nan")
    oos_n: int = 0
    warnings: list[str] = field(default_factory=list)


def state_keys(f: pd.DataFrame) -> pd.Series:
    rsi_bucket = np.digitize(f["rsi14"].to_numpy(), [30, 45, 55, 70])
    vol_bucket = np.digitize(f["rel_vol"].fillna(1).to_numpy(), [0.8, 1.2])
    keys = (
        np.where(f["ema20"] > f["ema50"], "E+", "E-")
        + np.where(f["st_dir"] == 1, "S+", "S-")
        + pd.Series(rsi_bucket, index=f.index).astype(str).to_numpy()
        + np.where(f["macd_hist"] > 0, "M+", "M-")
        + pd.Series(vol_bucket, index=f.index).astype(str).to_numpy()
        + np.where(f["adx14"] >= 20, "T", "R")
    )
    return pd.Series(keys, index=f.index)


def _wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def _labels(fwd: pd.Series, atr_pct: pd.Series, k: float) -> pd.Series:
    band = k * atr_pct
    lab = np.where(fwd > band, "UP", np.where(fwd < -band, "DOWN", "SIDEWAYS"))
    return pd.Series(lab, index=fwd.index)


def estimate(features: pd.DataFrame, cfg) -> dict[str, Forecast]:
    """features: compute_features() output for the base timeframe. Returns one Forecast per horizon."""
    f = features.reset_index(drop=True)
    n_bars = len(f)
    keys = state_keys(f)
    current_key = keys.iloc[-1]
    split = int(n_bars * cfg.train_fraction)
    results: dict[str, Forecast] = {}

    for name, h in HORIZONS.items():
        fwd = f["close"].shift(-h) / f["close"] - 1
        valid = fwd.notna() & f["atr_pct"].notna() & (f.index >= WARMUP)
        labels = _labels(fwd, f["atr_pct"], cfg.sideways_k)

        comparable = valid & (keys == current_key)
        n = int(comparable.sum())
        fc = Forecast(horizon=name, n=n, status="OK")

        # out-of-sample calibration using only the training portion for the table
        train = valid & (f.index < split)
        test = valid & (f.index >= split)
        table = pd.crosstab(keys[train], labels[train]).reindex(columns=list(LABELS), fill_value=0)
        if not table.empty:
            prior = labels[train].value_counts()
            baseline_label = prior.idxmax() if len(prior) else "SIDEWAYS"
            best = (table + 1).div((table + 1).sum(axis=1), axis=0).idxmax(axis=1)
            predicted = keys[test].map(best).fillna(baseline_label)
            acc = float((predicted == labels[test]).mean()) if test.any() else float("nan")
            base = float((labels[test] == baseline_label).mean()) if test.any() else float("nan")
            fc.oos_accuracy, fc.oos_baseline, fc.oos_n = acc, base, int(test.sum())

        if n < cfg.min_samples:
            fc.status = "INSUFFICIENT DATA"
            fc.warnings.append(f"Only {n} comparable historical setups (need {cfg.min_samples}).")
            results[name] = fc
            continue

        lab = labels[comparable]
        counts = lab.value_counts().reindex(list(LABELS), fill_value=0).to_numpy()
        smoothed = (counts + 1) / (counts + 1).sum()
        fc.p_up, fc.p_down, fc.p_sideways = (float(x) for x in smoothed)
        fc.p_up_ci = _wilson(int(counts[0]), n)
        rets = fwd[comparable]
        fc.expected_return = float(rets.mean())
        fc.median_return = float(rets.median())
        up_r = rets[lab == "UP"]
        dn_r = rets[lab == "DOWN"]
        fc.expected_up_move = float(up_r.mean()) if len(up_r) else 0.0
        fc.expected_down_move = float(dn_r.abs().mean()) if len(dn_r) else 0.0

        if not np.isnan(fc.oos_accuracy) and fc.oos_accuracy <= fc.oos_baseline:
            fc.warnings.append("Out of sample, this model does not beat always predicting the most common outcome. Treat the probabilities with caution.")
        if fc.oos_n < 100:
            fc.warnings.append(f"Out-of-sample test covers only {fc.oos_n} bars.")
        results[name] = fc
    return results
