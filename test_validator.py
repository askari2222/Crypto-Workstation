from datetime import datetime

import pandas as pd

from data.data_validator import validate


def make(rows):
    """rows: list of (ts_str, o, h, l, c, v)"""
    df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
    df["ts"] = pd.to_datetime(df["ts"])
    return df


def series_4h(n, start="2024-01-01 00:00"):
    idx = pd.date_range(start, periods=n, freq="4h")
    return make([(str(t), 1.0, 1.1, 0.9, 1.05, 100.0) for t in idx])


NOW = datetime(2030, 1, 1)


def test_clean_series_is_ok():
    r = validate(series_4h(20), "4H", now=NOW)
    assert r.status == "OK" and r.missing_candles == 0 and r.issues == []


def test_duplicates_keep_last():
    df = make([("2024-01-01 00:00", 1, 1.1, 0.9, 1.0, 10),
               ("2024-01-01 00:00", 2, 2.1, 1.9, 2.0, 20)])
    r = validate(df, "4H", now=NOW)
    assert r.duplicate_timestamps == 1 and r.rows_clean == 1
    assert r.clean["close"].iloc[0] == 2.0


def test_invalid_ohlc_excluded():
    df = make([("2024-01-01 00:00", 1, 0.5, 0.9, 1.0, 10),   # high below open
               ("2024-01-01 04:00", 1, 1.1, 1.2, 1.0, 10),   # low above close
               ("2024-01-01 08:00", 1, 1.1, 0.9, 1.0, 10)])
    r = validate(df, "4H", now=NOW)
    assert r.invalid_ohlc == 2 and r.rows_clean == 1


def test_non_positive_price_excluded():
    df = make([("2024-01-01 00:00", 0, 1.1, 0.0, 1.0, 10)])
    r = validate(df, "4H", now=NOW)
    assert r.invalid_ohlc == 1 and r.status == "Error"


def test_negative_volume_excluded_zero_volume_kept():
    df = make([("2024-01-01 00:00", 1, 1.1, 0.9, 1.0, -5),
               ("2024-01-01 04:00", 1, 1.1, 0.9, 1.0, 0)])
    r = validate(df, "4H", now=NOW)
    assert r.negative_volume == 1 and r.rows_clean == 1 and r.zero_volume == 1


def test_missing_candles_and_gap_list():
    df = series_4h(10).drop([3, 4]).reset_index(drop=True)   # two candles removed
    r = validate(df, "4H", now=NOW)
    assert r.missing_candles == 2
    assert len(r.gaps) == 1 and r.gaps[0].missing == 2
    assert r.status == "Warnings"


def test_irregular_interval_detected():
    base = series_4h(4)
    df = pd.concat([base.iloc[:2], base.iloc[2:].assign(ts=lambda d: d.ts + pd.Timedelta("2h"))])
    r = validate(df.reset_index(drop=True), "4H", now=NOW)
    assert r.irregular_intervals >= 1


def test_spacing_mismatch_with_label():
    df = pd.DataFrame({"ts": pd.date_range("2024-01-01", periods=10, freq="1h"),
                       "open": 1.0, "high": 1.1, "low": 0.9, "close": 1.0, "volume": 10.0})
    r = validate(df, "4H", now=NOW)
    assert any("labelled 4H" in i for i in r.issues)


def test_incomplete_last_candle_flagged():
    df = series_4h(5, start="2024-01-01 00:00")
    last = df["ts"].iloc[-1]
    r = validate(df, "4H", now=last + pd.Timedelta("1h"))
    assert r.last_candle_incomplete is True
    r2 = validate(df, "4H", now=last + pd.Timedelta("5h"))
    assert r2.last_candle_incomplete is False


def test_empty_dataset_is_error():
    r = validate(make([]), "4H", now=NOW)
    assert r.status == "Error"


def test_real_file_report():
    from tests.conftest import REAL_FILE
    from data.data_loader import load_candles_file
    if not REAL_FILE.exists():
        import pytest; pytest.skip("reference file not present")
    ld = load_candles_file(REAL_FILE)
    r = validate(ld.candles, "4H", now=datetime(2026, 12, 13, 2, 0))
    assert r.duplicate_timestamps == 0 and r.invalid_ohlc == 0
    assert r.missing_candles == 9 and len(r.gaps) == 7
    assert r.inferred_interval == pd.Timedelta("4h")
    assert r.last_candle_incomplete is True
    assert r.status == "Warnings"
