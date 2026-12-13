from datetime import datetime

from data.ingest import import_dataset
from tests.conftest import REAL_FILE, write_csv

NOW = datetime(2030, 1, 1)
HEADER = "Date,Time,Open,High,Low,Close,Volume\n"


def test_append_then_duplicate_file_is_detected(tmp_db, tmp_path, uploads):
    f = write_csv(tmp_path / "a.csv", HEADER + "05/31/2018,08:00:00,1,2,0.5,1.5,10\n"
                                              "05/31/2018,12:00:00,1,2,0.5,1.5,10\n")
    s1 = import_dataset(tmp_db, f, "XLMUSDT", "4H", "Binance", uploads_dir=uploads, now=NOW)
    assert s1.inserted == 2 and not s1.duplicate
    s2 = import_dataset(tmp_db, f, "XLMUSDT", "4H", "Binance", uploads_dir=uploads, now=NOW)
    assert s2.duplicate and s2.inserted == 0


def test_append_adds_new_candles_and_keeps_existing(tmp_db, tmp_path, uploads):
    f1 = write_csv(tmp_path / "1.csv", HEADER + "05/31/2018,08:00:00,1,2,0.5,1.5,10\n")
    f2 = write_csv(tmp_path / "2.csv", HEADER + "05/31/2018,08:00:00,9,9,9,9,9\n"
                                              "05/31/2018,12:00:00,1,2,0.5,1.5,10\n")
    import_dataset(tmp_db, f1, "XLMUSDT", "4H", "Binance", uploads_dir=uploads, now=NOW)
    s = import_dataset(tmp_db, f2, "XLMUSDT", "4H", "Binance", uploads_dir=uploads, now=NOW)
    assert s.inserted == 1 and s.skipped_existing == 1
    stored = tmp_db.load_candles("XLMUSDT", "4H", "Binance")
    assert len(stored) == 2 and stored["close"].iloc[0] == 1.5   # original kept


def test_replace_clears_series(tmp_db, tmp_path, uploads):
    f1 = write_csv(tmp_path / "1.csv", HEADER + "05/31/2018,08:00:00,1,2,0.5,1.5,10\n"
                                              "05/31/2018,12:00:00,1,2,0.5,1.5,10\n")
    f2 = write_csv(tmp_path / "2.csv", HEADER + "05/31/2018,08:00:00,3,4,2.5,3.5,10\n")
    import_dataset(tmp_db, f1, "XLMUSDT", "4H", "Binance", uploads_dir=uploads, now=NOW)
    s = import_dataset(tmp_db, f2, "XLMUSDT", "4H", "Binance", mode="replace", uploads_dir=uploads, now=NOW)
    assert s.inserted == 1
    assert len(tmp_db.load_candles("XLMUSDT", "4H", "Binance")) == 1


def test_sources_are_never_mixed(tmp_db, tmp_path, uploads):
    f = write_csv(tmp_path / "a.csv", HEADER + "05/31/2018,08:00:00,1,2,0.5,1.5,10\n")
    import_dataset(tmp_db, f, "XLMUSDT", "4H", "Binance", uploads_dir=uploads, now=NOW)
    import_dataset(tmp_db, f, "XLMUSDT", "4H", "OtherExchange", uploads_dir=uploads, now=NOW)
    assert len(tmp_db.load_candles("XLMUSDT", "4H", "Binance")) == 1
    assert len(tmp_db.load_candles("XLMUSDT", "4H", "OtherExchange")) == 1


def test_original_file_is_preserved_byte_for_byte(tmp_db, tmp_path, uploads):
    f = write_csv(tmp_path / "keep.csv", HEADER + "05/31/2018,08:00:00,1,2,0.5,1.5,10\n")
    s = import_dataset(tmp_db, f, "XLMUSDT", "4H", "Binance", uploads_dir=uploads, now=NOW)
    assert s.stored_path.exists()
    assert s.stored_path.read_bytes() == f.read_bytes()


def test_timezone_mismatch_blocks_append(tmp_db, tmp_path, uploads):
    f = write_csv(tmp_path / "a.csv", HEADER + "05/31/2018,08:00:00,1,2,0.5,1.5,10\n")
    g = write_csv(tmp_path / "b.csv", HEADER + "05/31/2018,12:00:00,1,2,0.5,1.5,10\n")
    import_dataset(tmp_db, f, "XLMUSDT", "4H", "Binance", uploads_dir=uploads, now=NOW)
    import pytest
    with pytest.raises(ValueError, match="timezone"):
        import_dataset(tmp_db, g, "XLMUSDT", "4H", "Binance", source_timezone="Asia/Singapore",
                       uploads_dir=uploads, now=NOW)


def test_all_invalid_file_leaves_existing_data_untouched(tmp_db, tmp_path, uploads):
    good = write_csv(tmp_path / "g.csv", HEADER + "05/31/2018,08:00:00,1,2,0.5,1.5,10\n")
    bad = write_csv(tmp_path / "x.csv", HEADER + "05/31/2018,08:00:00,1,0.5,2,1.5,10\n")
    import pytest
    import_dataset(tmp_db, good, "XLMUSDT", "4H", "Binance", uploads_dir=uploads, now=NOW)
    with pytest.raises(ValueError, match="left unchanged"):
        import_dataset(tmp_db, bad, "XLMUSDT", "4H", "Binance", mode="replace", uploads_dir=uploads, now=NOW)
    assert len(tmp_db.load_candles("XLMUSDT", "4H", "Binance")) == 1


def test_unknown_pair_and_timeframe_rejected(tmp_db, tmp_path, uploads):
    f = write_csv(tmp_path / "a.csv", HEADER + "05/31/2018,08:00:00,1,2,0.5,1.5,10\n")
    import pytest
    with pytest.raises(ValueError):
        import_dataset(tmp_db, f, "DOGEUSDT", "4H", "Binance", uploads_dir=uploads, now=NOW)
    with pytest.raises(ValueError):
        import_dataset(tmp_db, f, "XLMUSDT", "1D", "Binance", uploads_dir=uploads, now=NOW)


def test_health_matrix_partial_for_xlm(tmp_db, uploads):
    if not REAL_FILE.exists():
        import pytest; pytest.skip("reference file not present")
    import_dataset(tmp_db, REAL_FILE, "XLMUSDT", "4H", "Binance", uploads_dir=uploads)
    m = tmp_db.health_matrix(["BTCUSDT", "XLMUSDT"], ["15m", "1H", "4H"])
    assert m["XLMUSDT"]["data_status"] == "Partial"
    assert m["XLMUSDT"]["cells"]["15m"]["status"] == "Missing"
    assert m["XLMUSDT"]["cells"]["4H"]["status"] == "Loaded"
    assert m["BTCUSDT"]["data_status"] == "Missing"


def test_real_file_stored_with_full_history(tmp_db, uploads):
    if not REAL_FILE.exists():
        import pytest; pytest.skip("reference file not present")
    s = import_dataset(tmp_db, REAL_FILE, "XLMUSDT", "4H", "Binance", uploads_dir=uploads,
                       now=datetime(2026, 12, 13, 2, 0))
    assert s.inserted == 18698
    row = tmp_db.get_dataset("XLMUSDT", "4H", "Binance")
    assert row["rows"] == 18698 and row["start_ts"] == "2018-05-31 08:00:00"
    assert row["status"] == "Warnings"
