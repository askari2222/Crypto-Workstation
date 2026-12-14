from datetime import datetime

import pandas as pd
import pytest

from data.data_loader import ColumnMappingError, detect_columns, load_candles_file
from tests.conftest import write_csv


def test_detects_binance_headers():
    mapping, missing = detect_columns(["Date", "Time", "Open", "High", "Low", "Close", "Volume"])
    assert missing == []
    assert mapping["date"] == "Date" and mapping["close"] == "Close"


def test_detects_common_variations():
    mapping, missing = detect_columns(["Open Time", "O", "H", "L", "C", "Vol"])
    assert missing == []
    assert mapping["timestamp"] == "Open Time" and mapping["volume"] == "Vol"


def test_reports_missing_columns(tmp_path):
    f = write_csv(tmp_path / "bad.csv", "Date,Time,Open,High,Low\n05/31/2018,08:00:00,1,2,0.5\n")
    with pytest.raises(ColumnMappingError) as exc:
        load_candles_file(f)
    assert "close" in exc.value.missing and "volume" in exc.value.missing


def test_manual_override_resolves_missing_columns(tmp_path):
    f = write_csv(tmp_path / "odd.csv", "Stamp,Date,Open,High,Low,Last,Qty\n"
                  "x,05/31/2018 08:00:00,1,2,0.5,1.5,10\n")
    with pytest.raises(ColumnMappingError):
        load_candles_file(f)
    ld = load_candles_file(f, overrides={"timestamp": "Date", "close": "Last", "volume": "Qty"})
    assert ld.candles["close"].iloc[0] == 1.5


def test_month_first_is_default_for_ambiguous_dates(tmp_path):
    f = write_csv(tmp_path / "amb.csv", "Date,Time,Open,High,Low,Close,Volume\n"
                  "05/06/2018,08:00:00,1,2,0.5,1.5,10\n")
    ld = load_candles_file(f)
    assert ld.candles["ts"].iloc[0] == datetime(2018, 5, 6, 8)
    assert any("ambiguous" in w for w in ld.warnings)


def test_day_first_respected_when_specified(tmp_path):
    f = write_csv(tmp_path / "dmy.csv", "Date,Time,Open,High,Low,Close,Volume\n"
                  "06/05/2018,08:00:00,1,2,0.5,1.5,10\n")
    ld = load_candles_file(f, date_format="%d/%m/%Y")
    assert ld.candles["ts"].iloc[0] == datetime(2018, 5, 6, 8)


def test_blank_trailing_lines_are_not_counted_as_bad(tmp_path):
    f = write_csv(tmp_path / "trail.csv", "Date,Time,Open,High,Low,Close,Volume\n"
                  "05/31/2018,08:00:00,1,2,0.5,1.5,10\n\n\n")
    ld = load_candles_file(f)
    assert ld.rows_read == 1 and ld.unparseable_rows == 0


def test_unparseable_rows_are_counted_and_dropped(tmp_path):
    f = write_csv(tmp_path / "junk.csv", "Date,Time,Open,High,Low,Close,Volume\n"
                  "05/31/2018,08:00:00,1,2,0.5,1.5,10\n"
                  "05/31/2018,12:00:00,abc,2,0.5,1.5,10\n")
    ld = load_candles_file(f)
    assert len(ld.candles) == 1 and ld.unparseable_rows == 1


def test_epoch_milliseconds(tmp_path):
    f = write_csv(tmp_path / "epoch.csv", "timestamp,open,high,low,close,volume\n"
                  "1527753600000,1,2,0.5,1.5,10\n")
    ld = load_candles_file(f)
    assert ld.candles["ts"].iloc[0] == datetime(2018, 5, 31, 8, 0)


def test_source_timezone_converted_to_utc(tmp_path):
    f = write_csv(tmp_path / "sgt.csv", "Date,Time,Open,High,Low,Close,Volume\n"
                  "05/31/2018,08:00:00,1,2,0.5,1.5,10\n")
    ld = load_candles_file(f, source_timezone="Asia/Singapore")
    assert ld.candles["ts"].iloc[0] == datetime(2018, 5, 31, 0, 0)


def test_excel_xlsx_round_trip(tmp_path):
    pytest.importorskip("openpyxl")
    df = pd.DataFrame({"Date": ["05/31/2018", "05/31/2018"], "Time": ["08:00:00", "12:00:00"],
                       "Open": [1.0, 1.2], "High": [1.5, 1.6], "Low": [0.9, 1.1],
                       "Close": [1.2, 1.4], "Volume": [100, 200]})
    f = tmp_path / "data.xlsx"
    df.to_excel(f, index=False)
    ld = load_candles_file(f)
    assert len(ld.candles) == 2 and ld.candles["close"].iloc[1] == 1.4


def test_real_file_parses_cleanly():
    from tests.conftest import REAL_FILE
    if not REAL_FILE.exists():
        pytest.skip("reference file not present")
    ld = load_candles_file(REAL_FILE)
    assert ld.rows_read == 18698 and ld.unparseable_rows == 0 and ld.date_format == "%m/%d/%Y"
    assert ld.candles["ts"].is_monotonic_increasing
