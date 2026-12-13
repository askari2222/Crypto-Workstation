"""Multi-timeframe summary. 4H = direction, 1H = intermediate trend, 15m = entry timing."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from indicators.engine import compute_features

TF_WEIGHTS = {"4H": 0.5, "1H": 0.3, "15m": 0.2}


@dataclass
class TFSummary:
    timeframe: str
    loaded: bool
    source: str = ""
    end_ts: str = ""
    score: int = 0                 # sum of components, -4..+4
    bias: str = "Neutral"          # Bullish / Bearish / Neutral / Missing
    components: dict = field(default_factory=dict)
    structure_event: str = ""
    sweep: str = ""
    rsi: float = float("nan")
    adx: float = float("nan")
    divergence: str = ""


def summarise(features: pd.DataFrame, timeframe: str, source: str = "", end_ts: str = "") -> TFSummary:
    last = features.iloc[-1]
    comps = {
        "EMA 20 vs 50": 1 if last["ema20"] > last["ema50"] else -1,
        "Supertrend": int(last["st_dir"]),
        "Structure": int(last["structure_trend"]),
        "Momentum (MACD + RSI)": 1 if (last["macd_hist"] > 0 and last["rsi14"] > 50)
                                  else (-1 if (last["macd_hist"] < 0 and last["rsi14"] < 50) else 0),
    }
    score = int(sum(comps.values()))
    bias = "Bullish" if score >= 2 else ("Bearish" if score <= -2 else "Neutral")

    recent = features.tail(5)
    ev = [e for e in recent["event"] if e]
    sw = [s for s in recent["sweep"] if s]
    divergence = _divergence(features)
    return TFSummary(
        timeframe=timeframe, loaded=True, source=source, end_ts=str(end_ts), score=score, bias=bias,
        components=comps, structure_event=ev[-1] if ev else "", sweep=sw[-1] if sw else "",
        rsi=float(last["rsi14"]), adx=float(last["adx14"]), divergence=divergence,
    )


def _divergence(features: pd.DataFrame) -> str:
    from indicators.market_structure import rsi_divergence
    return rsi_divergence(features[["high", "low", "close"]].reset_index(drop=True),
                          features["rsi14"].reset_index(drop=True))


def alignment(summaries: dict[str, TFSummary], require_all: bool) -> dict:
    """Weighted agreement across timeframes. Positive = bullish, negative = bearish."""
    loaded = {tf: s for tf, s in summaries.items() if s.loaded}
    missing = [tf for tf, s in summaries.items() if not s.loaded]
    sign = {"Bullish": 1, "Bearish": -1, "Neutral": 0}
    total_w = sum(TF_WEIGHTS[tf] for tf in loaded) or 1.0
    score = sum(TF_WEIGHTS[tf] * sign[s.bias] for tf, s in loaded.items()) / total_w
    if not loaded:
        text = "No timeframes loaded"
    elif score >= 0.5:
        text = "Bullish alignment"
    elif score <= -0.5:
        text = "Bearish alignment"
    else:
        text = "Mixed / conflicting timeframes"
    anchor = summaries.get("4H")
    agree, disagree = [], []
    if anchor and anchor.loaded:
        for tf, s in loaded.items():
            if tf == "4H":
                continue
            (agree if sign[s.bias] == sign[anchor.bias] else disagree).append(tf)
    return {"score": round(float(score), 3), "text": text, "missing": missing,
            "agree_with_4h": agree, "disagree_with_4h": disagree,
            "complete": not missing or not require_all}
