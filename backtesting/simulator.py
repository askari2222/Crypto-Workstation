"""Historical strategy simulator for the Backtesting Lab.

Rules, chosen to avoid lookahead and unrealistic fills:
  * A signal is evaluated on a CLOSED bar t using only data up to t.
  * Entry is at the OPEN of bar t+1, plus slippage and fee.
  * Stop = entry -/+ stop_atr * ATR(t). Target = entry +/- target_atr * ATR(t).
  * If stop and target are both inside one bar, the stop is assumed to hit first (conservative).
  * Maximum holding period in bars. Exit at the close of that bar if neither level hits.
  * One position at a time. Fee and slippage are applied on both sides.
  * Results are shown in-sample (first train_fraction) and out-of-sample (the rest).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from indicators.engine import compute_features

CONDITIONS = {
    "EMA 20 > EMA 50": lambda f: f["ema20"] > f["ema50"],
    "Supertrend bullish": lambda f: f["st_dir"] == 1,
    "RSI above 50": lambda f: f["rsi14"] > 50,
    "MACD histogram above 0": lambda f: f["macd_hist"] > 0,
    "ADX above 20 (trending)": lambda f: f["adx14"] > 20,
    "Volume expansion (RVOL > 1.5)": lambda f: f["rel_vol"] > 1.5,
    "Bullish structure (trend = +1)": lambda f: f["structure_trend"] == 1,
    "Bullish CHoCH in last 5 bars": lambda f: f["event"].eq("CHOCH_BULL").rolling(5, min_periods=1).max().astype(bool),
    "Liquidity sweep low in last 5 bars": lambda f: f["sweep"].eq("SWEEP_LOW").rolling(5, min_periods=1).max().astype(bool),
}

BEARISH_MIRROR = {
    "EMA 20 > EMA 50": lambda f: f["ema20"] < f["ema50"],
    "Supertrend bullish": lambda f: f["st_dir"] == -1,
    "RSI above 50": lambda f: f["rsi14"] < 50,
    "MACD histogram above 0": lambda f: f["macd_hist"] < 0,
    "ADX above 20 (trending)": lambda f: f["adx14"] > 20,
    "Volume expansion (RVOL > 1.5)": lambda f: f["rel_vol"] > 1.5,
    "Bullish structure (trend = +1)": lambda f: f["structure_trend"] == -1,
    "Bullish CHoCH in last 5 bars": lambda f: f["event"].eq("CHOCH_BEAR").rolling(5, min_periods=1).max().astype(bool),
    "Liquidity sweep low in last 5 bars": lambda f: f["sweep"].eq("SWEEP_HIGH").rolling(5, min_periods=1).max().astype(bool),
}


@dataclass
class Rules:
    conditions: list[str]
    direction: str = "long"          # 'long' or 'short'
    stop_atr: float = 1.5
    target_atr: float = 3.0
    max_hold_bars: int = 12
    fee: float = 0.001
    slippage: float = 0.0005
    train_fraction: float = 0.7


@dataclass
class Trade:
    entry_idx: int
    exit_idx: int
    entry: float
    exit: float
    reason: str
    gross_ret: float
    net_ret: float
    regime: str


@dataclass
class Report:
    label: str
    trades: list[Trade] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)


def _signal(f: pd.DataFrame, rules: Rules) -> pd.Series:
    table = CONDITIONS if rules.direction == "long" else BEARISH_MIRROR
    sig = pd.Series(True, index=f.index)
    for name in rules.conditions:
        sig &= table[name](f).fillna(False).astype(bool)
    return sig


def run(candles: pd.DataFrame, rules: Rules) -> dict:
    f = compute_features(candles)
    sig = _signal(f, rules)
    n = len(f)
    split = int(n * rules.train_fraction)
    open_ = f["open"].to_numpy()
    high = f["high"].to_numpy()
    low = f["low"].to_numpy()
    close = f["close"].to_numpy()
    atr = f["atr14"].to_numpy()
    adx = f["adx14"].to_numpy()
    is_long = rules.direction == "long"
    trades: list[Trade] = []

    i = 200                             # warm-up
    while i < n - 1:
        if not (sig.iloc[i] and not np.isnan(atr[i])):
            i += 1
            continue
        entry_bar = i + 1
        raw_entry = open_[entry_bar]
        entry = raw_entry * (1 + rules.fee + rules.slippage) if is_long else raw_entry * (1 - rules.fee - rules.slippage)
        stop_lvl = raw_entry - rules.stop_atr * atr[i] if is_long else raw_entry + rules.stop_atr * atr[i]
        tgt_lvl = raw_entry + rules.target_atr * atr[i] if is_long else raw_entry - rules.target_atr * atr[i]
        regime = "trending" if adx[i] > 25 else ("ranging" if adx[i] <= 20 else "transition")

        exit_idx, exit_raw, reason = min(entry_bar + rules.max_hold_bars, n - 1), None, "time"
        for j in range(entry_bar, min(entry_bar + rules.max_hold_bars, n - 1) + 1):
            hit_stop = low[j] <= stop_lvl if is_long else high[j] >= stop_lvl
            hit_tgt = high[j] >= tgt_lvl if is_long else low[j] <= tgt_lvl
            if hit_stop:                  # conservative: stop wins if both are touched
                exit_idx, exit_raw, reason = j, stop_lvl, "stop"
                break
            if hit_tgt:
                exit_idx, exit_raw, reason = j, tgt_lvl, "target"
                break
        if exit_raw is None:
            exit_raw = close[exit_idx]
        exit_price = exit_raw * (1 - rules.fee - rules.slippage) if is_long else exit_raw * (1 + rules.fee + rules.slippage)
        gross = (exit_raw / raw_entry - 1) if is_long else (raw_entry / exit_raw - 1)
        net = (exit_price / entry - 1) if is_long else (entry / exit_price - 1)
        trades.append(Trade(entry_idx=entry_bar, exit_idx=exit_idx, entry=raw_entry, exit=exit_raw,
                            reason=reason, gross_ret=gross, net_ret=net, regime=regime))
        i = exit_idx + 1

    bh = f["close"].iloc[-1] / f["close"].iloc[200] - 1
    in_s = [t for t in trades if t.entry_idx < split]
    out_s = [t for t in trades if t.entry_idx >= split]
    return {
        "all": _metrics(trades, f, "all"),
        "in_sample": _metrics(in_s, f, "in-sample"),
        "out_of_sample": _metrics(out_s, f, "out-of-sample"),
        "by_regime": {r: _metrics([t for t in trades if t.regime == r], f, r)
                      for r in ("trending", "ranging", "transition")},
        "buy_and_hold": float(bh) if is_long else float(-bh),
        "trades": trades,
        "signal_bars": int(sig.sum()),
    }


def _metrics(trades: list[Trade], f: pd.DataFrame, label: str) -> dict:
    if not trades:
        return {"label": label, "trades": 0}
    rets = np.array([t.net_ret for t in trades])
    wins = rets[rets > 0]
    losses = rets[rets <= 0]
    equity = np.cumprod(1 + rets)
    peak = np.maximum.accumulate(equity)
    dd = (equity / peak - 1).min()
    gross_win, gross_loss = wins.sum(), -losses.sum()
    hold = np.mean([t.exit_idx - t.entry_idx for t in trades])
    return {
        "label": label,
        "trades": len(trades),
        "win_rate": float(len(wins) / len(rets)),
        "avg_win": float(wins.mean()) if len(wins) else 0.0,
        "avg_loss": float(losses.mean()) if len(losses) else 0.0,
        "profit_factor": float(gross_win / gross_loss) if gross_loss > 0 else float("inf"),
        "expectancy": float(rets.mean()),
        "total_return": float(equity[-1] - 1),
        "max_drawdown": float(dd),
        "avg_hold_bars": float(hold),
        "stops": sum(1 for t in trades if t.reason == "stop"),
        "targets": sum(1 for t in trades if t.reason == "target"),
        "time_exits": sum(1 for t in trades if t.reason == "time"),
    }
