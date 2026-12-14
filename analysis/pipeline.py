"""Full analysis for one pair: loads series, computes features, forecasts, decision, risk and explanation."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import numpy as np
import pandas as pd

from analysis.decision import decide
from analysis.probability import estimate
from analysis.risk import trade_plan
from analysis.series import best_series
from analysis.timeframes import alignment, summarise
from config.settings import PAIRS, TIMEFRAMES
from indicators.engine import compute_features
from indicators.market_structure import support_resistance


@dataclass
class PairAnalysis:
    pair: str
    price: float = float("nan")
    price_ts: str = ""
    data_status: str = "Missing"
    tf_info: dict = field(default_factory=dict)
    summaries: dict = field(default_factory=dict)
    alignment: dict = field(default_factory=dict)
    forecasts: dict = field(default_factory=dict)
    decision: dict = field(default_factory=dict)
    risk: dict = field(default_factory=dict)
    zones: list = field(default_factory=list)
    features: pd.DataFrame | None = None
    warnings: list = field(default_factory=list)
    explanation: str = ""

    def scanner_row(self) -> dict:
        h4 = self.summaries.get("4H")
        fc = self.forecasts.get(self.decision.get("horizon", "12h"))
        ok = fc is not None and fc.status == "OK"
        return {
            "pair": self.pair,
            "price": self.price,
            "trend_4h": h4.bias if h4 and h4.loaded else "Missing",
            "trend_1h": self.summaries["1H"].bias if "1H" in self.summaries and self.summaries["1H"].loaded else "Missing",
            "trend_15m": self.summaries["15m"].bias if "15m" in self.summaries and self.summaries["15m"].loaded else "Missing",
            "bullish": fc.p_up if ok else float("nan"),
            "bearish": fc.p_down if ok else float("nan"),
            "sideways": fc.p_sideways if ok else float("nan"),
            "decision": self.decision.get("bias", "WAIT"),
            "alignment": self.alignment.get("score", 0.0),
            "adx": h4.adx if h4 and h4.loaded else float("nan"),
            "expected_up": fc.expected_up_move if ok else float("nan"),
            "expected_down": fc.expected_down_move if ok else float("nan"),
            "risk_reward": self.risk.get("long", {}).get("risk_reward", float("nan")),
            "confidence": (fc.oos_accuracy - fc.oos_baseline) if ok and not np.isnan(fc.oos_accuracy) else float("nan"),
            "data_status": self.data_status,
            "price_ts": self.price_ts,
        }


def analyse_pair(db, pair: str, cfg, now: datetime) -> PairAnalysis:
    from ai.explanation import explain

    pa = PairAnalysis(pair=pair)
    series = {tf: best_series(db, pair, tf, now) for tf in TIMEFRAMES}
    for tf, s in series.items():
        pa.tf_info[tf] = ({"loaded": True, "source": s.source, "end_ts": str(s.end_ts),
                           "dropped_incomplete": s.dropped_incomplete, "bars": len(s.df)}
                          if s else {"loaded": False})

    loaded = [tf for tf, s in series.items() if s]
    pa.data_status = "Ready" if len(loaded) == len(TIMEFRAMES) else ("Partial" if loaded else "Missing")

    features: dict[str, pd.DataFrame] = {}
    for tf, s in series.items():
        if s is None:
            pa.summaries[tf] = _missing(tf)
            continue
        feat = compute_features(s.df, cfg)
        if len(feat) < 250:
            pa.warnings.append(f"{tf} has only {len(feat)} closed candles; too short for indicators, not used.")
            pa.summaries[tf] = _missing(tf)
            continue
        features[tf] = feat
        pa.summaries[tf] = summarise(feat, tf, s.source, s.end_ts)

    pa.alignment = alignment(pa.summaries, cfg.require_all_timeframes)

    base = cfg.base_timeframe
    base_series = series.get(base)
    if base_series is None or len(features.get(base, [])) < 250:
        pa.warnings.append(f"{base} data missing or too short (need ~250 closed candles).")
        pa.forecasts = {}
        pa.decision = {"bias": "WAIT", "horizon": cfg.decision_horizon, "reasons_for": [],
                       "reasons_against": [f"{base} data missing or too short."],
                       "confirmations": [f"Load {base} history."], "invalidation": [], "checks": {}}
        pa.explanation = explain(pa, cfg)
        return pa

    feat = features[base]
    pa.features = feat
    last = feat.iloc[-1]
    pa.price = float(last["close"])
    pa.price_ts = str(base_series.end_ts)
    pa.zones = support_resistance(feat, cfg.swing_lookback)

    age_bars = (pd.Timestamp(now) - base_series.end_ts) / pd.Timedelta(TIMEFRAMES[base])
    if age_bars > 2:
        pa.warnings.append(f"Stale data: last closed {base} candle is {base_series.end_ts}, "
                           f"about {age_bars:.0f} bars before now. Not live data.")

    pa.forecasts = estimate(feat, cfg)
    fc = pa.forecasts.get(cfg.decision_horizon)
    p_up = fc.p_up if fc and fc.status == "OK" else float("nan")
    p_dn = fc.p_down if fc and fc.status == "OK" else float("nan")
    pa.risk = trade_plan(pa.price, float(last["atr14"]), float(last["atr_pct"]), p_up, p_dn, cfg)

    last_high = last["last_swing_high"]
    last_low = last["last_swing_low"]
    pa.decision = decide(pa.forecasts, "OK", pa.summaries, pa.alignment,
                         int(last["structure_trend"]),
                         float(last_high) if not np.isnan(last_high) else float("nan"),
                         float(last_low) if not np.isnan(last_low) else float("nan"),
                         pa.risk, cfg)
    pa.explanation = explain(pa, cfg)
    return pa


def _missing(tf: str):
    from analysis.timeframes import TFSummary
    return TFSummary(timeframe=tf, loaded=False, bias="Missing")


def analyse_all(db_path, cfg, now: datetime, pairs=None) -> dict[str, PairAnalysis]:
    from data.database import Database
    db = Database(db_path)
    try:
        return {p: analyse_pair(db, p, cfg, now) for p in (pairs or PAIRS)}
    finally:
        db.close()


RANK_KEYS = {
    "Highest bullish probability": ("bullish", True),
    "Highest bearish probability": ("bearish", True),
    "Strongest trend (ADX)": ("adx", True),
    "Largest expected move": (None, True),
    "Best risk/reward": ("risk_reward", True),
    "Highest model confidence": ("confidence", True),
}


def rank(rows: list[dict], key: str) -> list[dict]:
    field, desc = RANK_KEYS[key]
    if field is None:
        f = lambda r: np.nan_to_num(r["expected_up"]) + np.nan_to_num(r["expected_down"])
    else:
        f = lambda r: (-np.inf if np.isnan(r[field]) else r[field])
    return sorted(rows, key=f, reverse=desc)
