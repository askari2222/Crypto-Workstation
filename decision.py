"""LONG BIAS / SHORT BIAS / WAIT, from transparent rules. Every rule is listed in the output."""
from __future__ import annotations

import math


def _label(name: str) -> str:
    return name.split(": ", 1)[1] if name.startswith(("LONG: ", "SHORT: ")) else name


def decide(forecasts: dict, base_status: str, summaries: dict, alignment: dict,
           structure_trend: int, last_swing_high: float, last_swing_low: float,
           plan: dict, cfg) -> dict:
    h = cfg.decision_horizon
    fc = forecasts.get(h)
    out = {"bias": "WAIT", "horizon": h, "p_up": None, "p_down": None, "p_sideways": None,
           "reasons_for": [], "reasons_against": [], "confirmations": [], "invalidation": [],
           "checks": {}}

    if base_status != "OK" or fc is None or fc.status != "OK":
        out["reasons_against"].append("Not enough comparable historical setups for a probability forecast.")
        out["confirmations"].append("More historical data on the 4H timeframe.")
        return out

    out["p_up"], out["p_down"], out["p_sideways"] = fc.p_up, fc.p_down, fc.p_sideways
    tf = summaries
    h4, h1, m15 = tf.get("4H"), tf.get("1H"), tf.get("15m")

    def tf_ok(s, want: str) -> tuple[bool, str]:
        if s is None or not s.loaded:
            return (not cfg.require_all_timeframes), "not loaded"
        return (s.bias == want), s.bias

    def side_checks(direction: str) -> dict:
        bull = direction == "LONG"
        p_side = fc.p_up if bull else fc.p_down
        p_opp = fc.p_down if bull else fc.p_up
        want = "Bullish" if bull else "Bearish"
        ok4, v4 = tf_ok(h4, want)
        ok1, v1 = tf_ok(h1, want)
        ok15, v15 = tf_ok(m15, want)
        rr_ok = plan["long" if bull else "short"]["risk_reward"] >= cfg.min_risk_reward
        ev = plan["long" if bull else "short"]["expected_value_pct"]
        struct_ok = structure_trend != (-1 if bull else 1)
        calib_ok = (not math.isnan(fc.oos_accuracy)) and fc.oos_accuracy > fc.oos_baseline
        return {
            f"{direction}: {h} {'UP' if bull else 'DOWN'} probability ≥ {cfg.min_probability:.0%}":
                (p_side >= cfg.min_probability, f"{p_side:.1%}"),
            f"{direction}: edge over opposite outcome ≥ {cfg.min_edge:.0%}":
                (p_side - p_opp >= cfg.min_edge, f"{(p_side - p_opp):+.1%}"),
            f"4H structure is {want.lower()}": (ok4, v4),
            f"1H trend confirms ({want.lower()})": (ok1, v1),
            f"15m entry confirmation ({want.lower()})": (ok15, v15),
            f"4H market structure not against {want.lower()}": (struct_ok, str(structure_trend)),
            f"Risk/reward ≥ {cfg.min_risk_reward}": (rr_ok, f"{plan['long' if bull else 'short']['risk_reward']:.2f}"),
            "Expected value after costs is positive": (
                (not math.isnan(ev)) and ev > 0, "n/a" if math.isnan(ev) else f"{ev:+.2f}%"),
            f"Volatility ≤ {cfg.max_atr_pct:.0%} ATR": (plan["atr_pct"] <= cfg.max_atr_pct, f"{plan['atr_pct']:.2%}"),
            "Model beats baseline out of sample": (calib_ok, f"{fc.oos_accuracy:.1%} vs {fc.oos_baseline:.1%}"
                                                  if not math.isnan(fc.oos_accuracy) else "n/a"),
        }

    long_checks = side_checks("LONG")
    short_checks = side_checks("SHORT")
    out["checks"] = {"LONG": {k: v[0] for k, v in long_checks.items()},
                     "SHORT": {k: v[0] for k, v in short_checks.items()},
                     "values": {k: v[1] for k, v in {**long_checks, **short_checks}.items()}}

    long_pass = all(v[0] for v in long_checks.values())
    short_pass = all(v[0] for v in short_checks.values())
    if long_pass and not short_pass:
        out["bias"], chosen = "LONG BIAS", long_checks
    elif short_pass and not long_pass:
        out["bias"], chosen = "SHORT BIAS", short_checks
    else:
        out["bias"] = "WAIT"
        # explain against the side that is closest to qualifying
        chosen = long_checks if sum(v[0] for v in long_checks.values()) >= sum(v[0] for v in short_checks.values()) else short_checks

    for name, (ok, value) in chosen.items():
        label = name.split(": ", 1)[1] if name.startswith(("LONG: ", "SHORT: ")) else name
        line = f"{label} ({value})"
        (out["reasons_for"] if ok else out["reasons_against"]).append(line)
    out["confirmations"] = [f"Still needed: {_label(n)}" for n, (ok, _) in chosen.items() if not ok]

    if out["bias"] == "LONG BIAS":
        out["invalidation"].append(f"A 4H close below the last confirmed swing low ({last_swing_low:.6g}).")
        out["invalidation"].append(f"Price reaching the stop at {plan['long']['stop']:.6g}.")
    elif out["bias"] == "SHORT BIAS":
        out["invalidation"].append(f"A 4H close above the last confirmed swing high ({last_swing_high:.6g}).")
        out["invalidation"].append(f"Price reaching the stop at {plan['short']['stop']:.6g}.")
    if alignment.get("text", "").startswith("Mixed"):
        out["reasons_against"].append("Timeframes are mixed.")
    return out
