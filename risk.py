"""Hypothetical trade plans. Analytical only: nothing here places or suggests an order."""
from __future__ import annotations

import math


def trade_plan(price: float, atr: float, atr_pct: float, p_up: float, p_down: float, cfg) -> dict:
    """Long and short scenario levels, plus approximate expected value under the stated costs.

    EV is an approximation: it treats the horizon's UP and DOWN probabilities as the chance of
    reaching target 2 and the stop respectively. It is useful for comparing setups, not as a
    forecast of any single trade.
    """
    cost_pct = 2 * (cfg.fee + cfg.slippage)            # round trip
    stop_pct = cfg.stop_atr * atr_pct
    t2_pct = cfg.target2_atr * atr_pct
    rr = cfg.target2_atr / cfg.stop_atr

    def side(direction: str) -> dict:
        if direction == "LONG":
            stop = price - cfg.stop_atr * atr
            t1, t2 = price + cfg.target1_atr * atr, price + cfg.target2_atr * atr
            ev = (p_up * t2_pct - p_down * stop_pct - cost_pct) if not math.isnan(p_up) else float("nan")
        else:
            stop = price + cfg.stop_atr * atr
            t1, t2 = price - cfg.target1_atr * atr, price - cfg.target2_atr * atr
            ev = (p_down * t2_pct - p_up * stop_pct - cost_pct) if not math.isnan(p_up) else float("nan")
        return {"entry": price, "stop": stop, "target1": t1, "target2": t2,
                "risk_reward": rr, "expected_value_pct": ev * 100 if not math.isnan(ev) else float("nan")}

    return {"atr": atr, "atr_pct": atr_pct, "stop_pct": stop_pct * 100, "target2_pct": t2_pct * 100,
            "round_trip_cost_pct": cost_pct * 100, "long": side("LONG"), "short": side("SHORT")}
