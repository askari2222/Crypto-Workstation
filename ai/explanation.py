"""Plain-English explanation built ONLY from computed values. No invented numbers, no certainty language.

This is a deterministic template layer. It states what the model calculated, what conflicts,
and what would change the assessment. An LLM can be placed in front of this later, but it must
receive these same facts and must not override them.
"""
from __future__ import annotations

import math


def _pct(x: float) -> str:
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.0%}"


def explain(pa, cfg) -> str:
    lines: list[str] = []
    h = cfg.decision_horizon
    fc = pa.forecasts.get(h) if pa.forecasts else None
    bias = pa.decision.get("bias", "WAIT")

    if pa.price == pa.price:  # not NaN
        lines.append(f"{pa.pair} last closed price is {pa.price:.6g} at {pa.price_ts} (UTC).")
    else:
        lines.append(f"{pa.pair}: no usable 4H price data.")

    h4 = pa.summaries.get("4H")
    if h4 and h4.loaded:
        lines.append(f"4H reads {h4.bias.lower()} ({_components_text(h4)}).")
    loaded_mid = [pa.summaries[tf] for tf in ("1H", "15m") if tf in pa.summaries and pa.summaries[tf].loaded]
    for s in loaded_mid:
        lines.append(f"{s.timeframe} reads {s.bias.lower()}.")
    missing = pa.alignment.get("missing", [])
    if missing:
        lines.append(f"Not loaded: {', '.join(missing)}. Those timeframes are not assumed.")
    lines.append(f"Timeframe alignment: {pa.alignment.get('text', 'n/a')}.")

    if fc and fc.status == "OK":
        lines.append(
            f"Over the next {h}, the historical comparable setups ({fc.n} matches) gave "
            f"UP {_pct(fc.p_up)}, DOWN {_pct(fc.p_down)}, SIDEWAYS {_pct(fc.p_sideways)}. "
            f"Median return {fc.median_return:+.2%}."
        )
        if not math.isnan(fc.oos_accuracy):
            verdict = "beats" if fc.oos_accuracy > fc.oos_baseline else "does not beat"
            lines.append(
                f"On the held-out later data, the model was right {fc.oos_accuracy:.1%} of the time versus "
                f"{fc.oos_baseline:.1%} for always guessing the most common outcome, so it {verdict} that baseline."
            )
    elif fc:
        lines.append(f"The probability forecast is INSUFFICIENT DATA: {fc.n} comparable setups, need {cfg.min_samples}.")

    lines.append(f"Decision: {bias}.")
    if pa.decision.get("reasons_against"):
        lines.append("Not met: " + "; ".join(pa.decision["reasons_against"]) + ".")
    if pa.decision.get("confirmations") and bias == "WAIT":
        needed = [c.replace("Still needed: ", "") for c in pa.decision["confirmations"]]
        lines.append("What would change this: " + "; ".join(needed) + ".")
    if pa.decision.get("invalidation"):
        lines.append("Invalidation: " + " ".join(pa.decision["invalidation"]))

    for w in pa.warnings:
        lines.append(f"Warning: {w}")
    lines.append("These are historical frequencies and a hypothetical plan, not a prediction or a guaranteed trade.")
    return " ".join(lines)


def _components_text(s) -> str:
    parts = [f"{name}: {'+' if v > 0 else ''}{v}" for name, v in s.components.items()]
    return ", ".join(parts)
