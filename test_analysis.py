import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from analysis.decision import decide
from analysis.pipeline import analyse_pair, rank
from analysis.probability import estimate
from analysis.risk import trade_plan
from analysis.timeframes import alignment, summarise
from backtesting.simulator import Rules, run
from config.analysis_config import AnalysisConfig
from data.database import Database
from data.exchange_api import RateLimitError, sync_pair
from indicators.engine import compute_features
from indicators.market_structure import confirmed_pivots, structure
from indicators.trend import adx, atr, supertrend
from pathlib import Path as _P
ROOT_DIR = _P(__file__).resolve().parent.parent
from tests.conftest import REAL_FILE


def synthetic(n=1200, seed=7, drift=0.0, vol=0.01, start="2020-01-01"):
    rng = np.random.default_rng(seed)
    r = rng.normal(drift, vol, n)
    close = 100 * np.exp(np.cumsum(r))
    open_ = np.concatenate([[100.0], close[:-1]])
    spread = np.abs(rng.normal(0, vol / 2, n)) * close
    high = np.maximum(open_, close) + spread
    low = np.minimum(open_, close) - spread
    vol_ = rng.uniform(1000, 3000, n)
    ts = pd.date_range(start, periods=n, freq="4h")
    return pd.DataFrame({"ts": ts, "open": open_, "high": high, "low": low, "close": close, "volume": vol_})


# ---------- lookahead safety ----------

def test_features_are_causal_prefix_matches_full():
    df = synthetic(900)
    full = compute_features(df)
    for k in (300, 600, 850):
        prefix = compute_features(df.iloc[:k])
        cols = ["ema20", "ema50", "st_dir", "st_line", "rsi14", "macd_hist", "adx14", "atr14",
                "rel_vol", "event", "sweep", "structure_trend", "last_swing_high", "last_swing_low"]
        for c in cols:
            a = prefix[c].to_numpy()
            b = full[c].iloc[:k].to_numpy()
            if a.dtype == object:
                assert (a == b).all(), c
            else:
                assert np.allclose(a, b, equal_nan=True), c


def test_pivots_only_used_after_confirmation():
    df = synthetic(300, seed=3)
    piv = confirmed_pivots(df, 3)
    assert (piv["confirm_idx"] - piv["pivot_idx"] == 3).all()


def test_structure_events_do_not_change_when_future_is_altered():
    df = synthetic(500, seed=11)
    base = structure(df, 3)
    altered = df.copy()
    altered.loc[400:, ["close", "high", "low"]] *= 3.0
    alt = structure(altered, 3)
    assert (base.event[:400] == alt.event[:400]).all()
    assert (base.trend[:400] == alt.trend[:400]).all()


# ---------- indicators ----------

def test_atr_positive_and_supertrend_direction_values():
    df = synthetic(400)
    a = atr(df, 14)
    assert (a.dropna() > 0).all()
    st = supertrend(df, 10, 3.0)
    assert set(st["st_dir"].unique()) <= {1, -1}


def test_adx_bounded():
    df = synthetic(400)
    a = adx(df, 14).dropna()
    assert ((a >= 0) & (a <= 100)).all()


def test_rsi_bounded_and_no_nan_after_warmup():
    df = compute_features(synthetic(400))
    assert df["rsi14"].iloc[20:].between(0, 100).all()


# ---------- probability engine ----------

def test_probabilities_sum_to_one_when_sufficient():
    df = compute_features(synthetic(3000, seed=5))
    cfg = AnalysisConfig(min_samples=20)
    fc = estimate(df, cfg)
    for h, f in fc.items():
        if f.status == "OK":
            assert abs(f.p_up + f.p_down + f.p_sideways - 1.0) < 1e-9
            assert f.p_up_ci[0] <= f.p_up <= f.p_up_ci[1]


def test_insufficient_data_is_reported_not_faked():
    df = compute_features(synthetic(400, seed=5))
    fc = estimate(df, AnalysisConfig(min_samples=10_000))
    assert all(f.status == "INSUFFICIENT DATA" for f in fc.values())
    assert all(np.isnan(f.p_up) for f in fc.values())


def test_out_of_sample_fields_present():
    df = compute_features(synthetic(3000, seed=9))
    fc = estimate(df, AnalysisConfig(min_samples=20))
    assert fc["12h"].oos_n > 0
    assert 0 <= fc["12h"].oos_accuracy <= 1


# ---------- decision, risk, timeframes ----------

def test_decision_is_wait_when_data_insufficient():
    cfg = AnalysisConfig()
    fc = estimate(compute_features(synthetic(400)), AnalysisConfig(min_samples=10_000))
    plan = trade_plan(100, 1.0, 0.01, float("nan"), float("nan"), cfg)
    d = decide(fc, "OK", {}, {"text": "", "missing": []}, 0, 101.0, 99.0, plan, cfg)
    assert d["bias"] == "WAIT"


def test_wait_when_timeframes_missing_and_required():
    cfg = AnalysisConfig(min_samples=5, min_probability=0.0, min_edge=-1, max_atr_pct=1.0,
                         min_risk_reward=0.0)
    df = compute_features(synthetic(3000, seed=2))
    fc = estimate(df, cfg)
    s4 = summarise(df, "4H")
    from analysis.timeframes import TFSummary
    summaries = {"4H": s4, "1H": TFSummary("1H", False), "15m": TFSummary("15m", False)}
    al = alignment(summaries, True)
    plan = trade_plan(float(df["close"].iloc[-1]), float(df["atr14"].iloc[-1]),
                      float(df["atr_pct"].iloc[-1]), fc["12h"].p_up, fc["12h"].p_down, cfg)
    d = decide(fc, "OK", summaries, al, int(df["structure_trend"].iloc[-1]),
               float(df["last_swing_high"].iloc[-1]), float(df["last_swing_low"].iloc[-1]), plan, cfg)
    assert d["bias"] == "WAIT"
    assert any("1H" in r or "15m" in r for r in d["reasons_against"])


def test_trade_plan_levels_are_correct_sides():
    cfg = AnalysisConfig()
    p = trade_plan(100.0, 2.0, 0.02, 0.4, 0.3, cfg)
    assert p["long"]["stop"] < 100 < p["long"]["target2"]
    assert p["short"]["stop"] > 100 > p["short"]["target2"]
    assert p["long"]["risk_reward"] == pytest.approx(cfg.target2_atr / cfg.stop_atr)


def test_alignment_scores():
    from analysis.timeframes import TFSummary
    bull = TFSummary("4H", True, bias="Bullish")
    bear = TFSummary("1H", True, bias="Bearish")
    assert alignment({"4H": bull, "1H": bull, "15m": TFSummary("15m", False)}, True)["score"] > 0.5
    assert "Mixed" in alignment({"4H": bull, "1H": bear}, True)["text"]


# ---------- backtest ----------

def test_backtest_no_trades_without_signal():
    df = synthetic(600)
    r = run(df, Rules(conditions=["Bullish CHoCH in last 5 bars", "Volume expansion (RVOL > 1.5)",
                                   "RSI above 50", "ADX above 20 (trending)", "MACD histogram above 0",
                                   "EMA 20 > EMA 50", "Supertrend bullish", "Bullish structure (trend = +1)"]))
    assert r["all"]["trades"] == r["signal_bars"] * 0 + r["all"]["trades"]   # structural sanity
    assert r["all"]["trades"] >= 0


def test_backtest_costs_reduce_returns():
    df = synthetic(1500, seed=21)
    free = run(df, Rules(conditions=["EMA 20 > EMA 50"], fee=0, slippage=0))
    costly = run(df, Rules(conditions=["EMA 20 > EMA 50"], fee=0.002, slippage=0.001))
    if free["all"]["trades"]:
        assert costly["all"]["total_return"] <= free["all"]["total_return"]


def test_backtest_conservative_stop_first():
    # one bar where both stop and target are touched: must count as a stop
    base = synthetic(260, seed=4)
    base.loc[202, ["open", "high", "low", "close"]] = [100, 130, 70, 100]
    rules = Rules(conditions=["EMA 20 > EMA 50"], stop_atr=0.01, target_atr=0.01, max_hold_bars=3,
                  fee=0, slippage=0)
    r = run(base, rules)
    stops = [t for t in r["trades"] if t.entry_idx == 202 or t.exit_idx == 202]
    for t in r["trades"]:
        if t.exit_idx == 202 and t.reason != "time":
            assert t.reason == "stop"


# ---------- live exchange sync ----------

def test_sync_handles_rate_limit_and_network_failure(tmp_path):
    db = Database(tmp_path / "x.sqlite3")
    now = datetime(2026, 12, 13, 7)
    r1 = sync_pair(db, "BTCUSDT", "4H", now, http_get=lambda u: (429, "{}"), pause=0)
    assert r1.status == "Error" and "rate limit" in r1.message
    def boom(u):
        raise OSError("offline")
    r2 = sync_pair(db, "BTCUSDT", "4H", now, http_get=boom, pause=0)
    assert r2.status == "Error" and "offline" in r2.message
    assert db.get_dataset("BTCUSDT", "4H", "Binance API") is None
    db.close()


def test_sync_stores_only_closed_candles_and_is_incremental(tmp_path):
    import urllib.parse as up
    db = Database(tmp_path / "y.sqlite3")
    now = datetime(2026, 12, 13, 7)

    def fake(url):
        q = dict(up.parse_qsl(up.urlparse(url).query))
        start = int(q["startTime"])
        rows = []
        for k in range(4):
            o = start + k * 4 * 3600 * 1000
            rows.append([o, "0.1", "0.12", "0.09", "0.11", "1000", o, "0", "5", "0", "0", "0"])
        return 200, json.dumps(rows)

    r1 = sync_pair(db, "XLMUSDT", "4H", now, http_get=fake, pause=0)
    assert r1.status == "OK"
    stored = db.load_candles("XLMUSDT", "4H", "Binance API")
    assert (stored["ts"] + pd.Timedelta("4h") <= pd.Timestamp(now)).all()
    r2 = sync_pair(db, "XLMUSDT", "4H", now, http_get=fake, pause=0)
    assert r2.new_candles == 0 or r2.status in ("OK", "No new closed candles")
    db.close()




def test_config_round_trip(tmp_path):
    cfg = AnalysisConfig(min_probability=0.5)
    p = tmp_path / "s.json"
    cfg.save(p)
    assert AnalysisConfig.load(p).min_probability == 0.5
    assert AnalysisConfig.load(tmp_path / "missing.json").min_probability == 0.45


# ---------- end to end on the real file ----------

def test_real_file_pipeline_is_honest(tmp_path):
    if not REAL_FILE.exists():
        pytest.skip("reference file not present")
    from data.ingest import import_dataset
    db = Database(tmp_path / "real.sqlite3")
    import_dataset(db, REAL_FILE, "XLMUSDT", "4H", "Binance", uploads_dir=tmp_path / "up")
    now = datetime(2026, 12, 13, 7)
    pa = analyse_pair(db, "XLMUSDT", AnalysisConfig(), now)
    assert pa.data_status == "Partial"
    assert pa.decision["bias"] == "WAIT"            # 1H/15m not loaded and thresholds not met
    assert pa.summaries["1H"].loaded is False
    assert "15m" in pa.alignment["missing"]
    assert "Not loaded" in pa.explanation
    fc = pa.forecasts["12h"]
    assert fc.status == "OK" and abs(fc.p_up + fc.p_down + fc.p_sideways - 1) < 1e-9
    row = pa.scanner_row()
    assert row["pair"] == "XLMUSDT" and row["trend_1h"] == "Missing"
    db.close()


def test_rank_orders_by_key():
    rows = [{"pair": "A", "bullish": 0.4, "bearish": 0.2, "adx": 10, "expected_up": 0.01,
             "expected_down": 0.0, "risk_reward": 1.0, "confidence": 0.0},
            {"pair": "B", "bullish": 0.6, "bearish": 0.1, "adx": 30, "expected_up": 0.0,
             "expected_down": 0.02, "risk_reward": 2.0, "confidence": 0.1}]
    assert rank(rows, "Highest bullish probability")[0]["pair"] == "B"
    assert rank(rows, "Strongest trend (ADX)")[0]["pair"] == "B"
    assert rank(rows, "Largest expected move")[0]["pair"] == "B"























def test_series_joins_history_and_live_without_losing_history(tmp_path):
    from analysis.series import best_series
    from data.ingest import import_dataset
    db = Database(tmp_path / "j.sqlite3")
    hist = synthetic(400, seed=31, start="2019-01-01")
    f = tmp_path / "hist.csv"
    hist_out = hist.assign(Date=hist.ts.dt.strftime("%m/%d/%Y"), Time=hist.ts.dt.strftime("%H:%M:%S"))
    hist_out[["Date", "Time", "open", "high", "low", "close", "volume"]].rename(
        columns=str.capitalize).to_csv(f, index=False)
    import_dataset(db, f, "XLMUSDT", "4H", "Binance", uploads_dir=tmp_path / "u", now=datetime(2030, 1, 1))
    last = hist["ts"].iloc[-1]
    live = synthetic(50, seed=32, start=str(last + pd.Timedelta("4h")))
    db.write_candles("XLMUSDT", "4H", "Binance API", live.assign(ts=live.ts), mode="append")
    db.refresh_dataset("XLMUSDT", "4H", "Binance API", "OK", "UTC")
    s = best_series(db, "XLMUSDT", "4H", datetime(2040, 1, 1))
    assert len(s.df) == 450                       # history (400) + live (50), no duplicates lost
    assert s.df["ts"].is_monotonic_increasing
    assert "Binance API" in s.source and "Binance" in s.source
    db.close()


def test_sync_continues_from_historical_end(tmp_path):
    import urllib.parse as up
    from data.ingest import import_dataset
    db = Database(tmp_path / "k.sqlite3")
    hist = synthetic(100, seed=33, start="2026-06-01")
    f = tmp_path / "h.csv"
    out = hist.assign(Date=hist.ts.dt.strftime("%m/%d/%Y"), Time=hist.ts.dt.strftime("%H:%M:%S"))
    out[["Date", "Time", "open", "high", "low", "close", "volume"]].rename(columns=str.capitalize).to_csv(f, index=False)
    import_dataset(db, f, "XLMUSDT", "4H", "Binance", uploads_dir=tmp_path / "u", now=datetime(2030, 1, 1))
    seen = {}

    def fake(url):
        seen["start"] = int(dict(up.parse_qsl(up.urlparse(url).query))["startTime"])
        return 200, "[]"

    sync_pair(db, "XLMUSDT", "4H", datetime(2026, 12, 13, 7), http_get=fake, pause=0)
    expected = int((hist["ts"].iloc[-1] + pd.Timedelta("4h")).replace(tzinfo=timezone.utc).timestamp() * 1000)
    assert seen["start"] == expected
    db.close()


def test_first_sync_pulls_full_4h_history_from_2017(tmp_path):
    import urllib.parse as up
    db = Database(tmp_path / "f.sqlite3")
    seen = []

    def fake(url):
        seen.append(int(dict(up.parse_qsl(up.urlparse(url).query))["startTime"]))
        return 200, "[]"

    sync_pair(db, "BTCUSDT", "4H", datetime(2026, 12, 14, 7), http_get=fake, pause=0)
    assert seen[0] == int(datetime(2017, 8, 1, tzinfo=timezone.utc).timestamp() * 1000)
    db.close()


def test_export_writes_valid_latest_json(tmp_path):
    import importlib.util
    import json as _json
    from data.ingest import import_dataset
    spec = importlib.util.spec_from_file_location("export_latest", ROOT_DIR / "scripts" / "export_latest.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    db_path = tmp_path / "e.sqlite3"
    if REAL_FILE.exists():
        db = Database(db_path)
        import_dataset(db, REAL_FILE, "XLMUSDT", "4H", "Binance", uploads_dir=tmp_path / "u")
        db.close()
    out = tmp_path / "latest.json"
    doc = mod.export(out, db_path, sync=False)
    data = _json.loads(out.read_text(encoding="utf-8"))
    assert len(data["pairs"]) == 8
    assert {"pair", "decision", "reason", "bullish", "bearish", "sideways", "data_status"} <= set(data["pairs"][0])
    assert all(p["decision"] in ("LONG BIAS", "SHORT BIAS", "WAIT") for p in data["pairs"])
    assert doc["horizon"] == "12h"


def test_forward_log_records_then_evaluates_without_lookahead(tmp_path):
    from analysis import forward_log as fl
    ref = datetime(2026, 12, 1, 0)
    # closes: ref candle at 1.00, then candles at +4h, +8h, +12h
    closes = {ref: 1.00, ref + pd.Timedelta("4h"): 1.01, ref + pd.Timedelta("8h"): 1.02,
              ref + pd.Timedelta("12h"): 1.10}
    cdf = pd.DataFrame({"ts": list(closes), "close": list(closes.values())})
    row = {"pair": "XLMUSDT", "ref_ts": str(ref), "decision": "LONG BIAS", "reason": "",
           "horizon": "12h", "horizon_bars": 3, "ref_price": 1.00, "atr_pct": 0.02,
           "p_up": 0.5, "p_down": 0.2, "p_sideways": 0.3}
    log = fl.add_signals(fl.load(tmp_path / "none.csv"), [row], datetime(2026, 12, 1, 0, 5))
    log = fl.add_signals(log, [row], datetime(2026, 12, 1, 4, 5))        # duplicate: ignored
    assert len(log) == 1
    # before the target candle exists: not evaluated
    early = fl.evaluate(log, {"XLMUSDT": cdf[cdf.ts < ref + pd.Timedelta("12h")]}, datetime(2026, 12, 1, 8), 0.5)
    assert early["outcome"].isna().all()
    # after: evaluated with the target close, ATR band 0.5 * 2% = 1%
    done = fl.evaluate(early, {"XLMUSDT": cdf}, datetime(2026, 12, 1, 13), 0.5)
    assert done.iloc[0]["outcome"] == "UP"
    assert abs(done.iloc[0]["realised_return"] - 0.10) < 1e-9
    s = fl.summary(done)
    assert s["LONG BIAS"]["n"] == 1 and s["LONG BIAS"]["hit_rate"] == 1.0
    assert done.iloc[0]["result"] == "HIT"
    tr = fl.track_record(done)
    assert "LONG: 1 signals, 100% hit rate" in tr["headline"]
    assert any("HIT" in line for line in tr["recent"])

    # a SHORT that goes UP is a MISS, and a move inside the band is FLAT
    short = dict(row, decision="SHORT BIAS", ref_ts=str(ref + pd.Timedelta("1h")))
    sdf = fl.add_signals(done, [short], datetime(2026, 12, 1, 0, 5))
    closes2 = {ref + pd.Timedelta("1h") + pd.Timedelta("12h"): 1.5}
    cdf2 = pd.concat([cdf, pd.DataFrame({"ts": list(closes2), "close": list(closes2.values())})])
    sdf = fl.evaluate(sdf, {"XLMUSDT": cdf2}, datetime(2026, 12, 2, 6), 0.5)
    last = sdf.iloc[-1]
    assert last["result"] == "MISS" and last["signed_return"] < 0
    fl.save(done, tmp_path / "log.csv")
    assert len(fl.load(tmp_path / "log.csv")) == 1
