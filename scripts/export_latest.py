"""Run the full analysis for every pair and write docs/latest.json for the phone app.

Usage:
    python scripts/export_latest.py --out docs/latest.json --db /tmp/signals.sqlite3

Without --no-sync it first pulls the latest Binance data (and full 4H history on a fresh database).
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from analysis import forward_log  # noqa: E402
from analysis.pipeline import analyse_pair  # noqa: E402
from analysis.series import best_series  # noqa: E402
from config.analysis_config import AnalysisConfig  # noqa: E402
from config.settings import PAIRS  # noqa: E402
from data.database import Database  # noqa: E402
from data.exchange_api import sync_all  # noqa: E402


def _num(x, digits=4):
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    return round(float(x), digits)


def summarise(pa, cfg: AnalysisConfig) -> dict:
    fc = pa.forecasts.get(cfg.decision_horizon)
    ok = fc is not None and fc.status == "OK"
    reasons = pa.decision.get("reasons_against", [])
    reason = reasons[0] if reasons else "All checks passed."
    if pa.decision.get("bias") == "WAIT" and not reasons:
        reason = "No clear setup."
    return {
        "pair": pa.pair,
        "decision": pa.decision.get("bias", "WAIT"),
        "reason": reason,
        "price": _num(pa.price, 8),
        "price_ts": pa.price_ts,
        "bullish": _num(fc.p_up) if ok else None,
        "bearish": _num(fc.p_down) if ok else None,
        "sideways": _num(fc.p_sideways) if ok else None,
        "data_status": pa.data_status,
        "warnings": len(pa.warnings),
    }


def export(out_path: Path, db_path: Path, sync: bool = True, log_path: Path | None = None,
           summary_path: Path | None = None) -> dict:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    cfg = AnalysisConfig.load()
    if sync:
        results = sync_all(db_path, now)
        for r in results:
            print(f"sync {r.pair:10} {r.timeframe:4} {r.status}: {r.message}")
        if results and all(r.status == "Error" for r in results):
            print("WARNING: every Binance request failed. Latest data could not be fetched.")
    db = Database(db_path)
    try:
        analyses = {pair: analyse_pair(db, pair, cfg, now) for pair in PAIRS}
        rows = [summarise(analyses[pair], cfg) for pair in PAIRS]
        candles = {}
        for pair in PAIRS:
            s = best_series(db, pair, "4H", now)
            if s is not None:
                candles[pair] = s.df
    finally:
        db.close()

    track = None
    if log_path is not None:
        log = forward_log.load(log_path)
        new_rows = []
        for pair in PAIRS:
            pa = analyses[pair]
            if pa.price != pa.price or pa.price_ts == "":
                continue
            fc = pa.forecasts.get(cfg.decision_horizon)
            ok = fc is not None and fc.status == "OK"
            new_rows.append({
                "pair": pair, "ref_ts": pa.price_ts, "decision": pa.decision.get("bias", "WAIT"),
                "reason": summarise(pa, cfg)["reason"], "horizon": cfg.decision_horizon,
                "horizon_bars": forward_log.HORIZON_BARS[cfg.decision_horizon],
                "ref_price": pa.price, "atr_pct": pa.risk.get("atr_pct"),
                "p_up": fc.p_up if ok else None, "p_down": fc.p_down if ok else None,
                "p_sideways": fc.p_sideways if ok else None,
            })
        log = forward_log.add_signals(log, new_rows, now)
        log = forward_log.evaluate(log, candles, now, cfg.sideways_k)
        forward_log.save(log, log_path)
        track = forward_log.track_record(log)
        if summary_path is not None:
            summary_path.parent.mkdir(parents=True, exist_ok=True)
            summary_path.write_text(json.dumps(forward_log.summary(log), indent=2), encoding="utf-8")
    doc = {
        "generated_at_utc": now.strftime("%Y-%m-%d %H:%M:%SZ"),
        "horizon": cfg.decision_horizon,
        "note": "Analysis output for information only. Not a trading instruction.",
        "track_record": track,
        "pairs": rows,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return doc


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="docs/latest.json")
    ap.add_argument("--db", default=str(ROOT / "data_store" / "workstation.sqlite3"))
    ap.add_argument("--no-sync", action="store_true")
    ap.add_argument("--log", default=str(ROOT / "forward" / "forward_log.csv"))
    ap.add_argument("--summary", default=str(ROOT / "docs" / "forward_summary.json"))
    args = ap.parse_args()
    doc = export(Path(args.out), Path(args.db), sync=not args.no_sync,
                 log_path=Path(args.log), summary_path=Path(args.summary))
    for row in doc["pairs"]:
        print(f"{row['pair']:10} {row['decision']:10} {row['reason']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())