from data.file_naming import infer_pair, infer_timeframe


def test_reference_filename():
    name = "binance_api_XLMUSDT_4h_Excel.csv"
    assert infer_pair(name) == "XLMUSDT"
    assert infer_timeframe(name) == "4H"


def test_common_timeframe_spellings():
    assert infer_timeframe("BTCUSDT-15m.csv") == "15m"
    assert infer_timeframe("ETHUSDT_1H.csv") == "1H"
    assert infer_timeframe("ETHUSDT_60m.csv") == "1H"
    assert infer_timeframe("SOL_240min.csv") is None   # unrecognised spelling: user must choose


def test_unknown_or_ambiguous_returns_none():
    assert infer_pair("mystery_data.csv") is None
    assert infer_pair("BTCUSDT_vs_ETHUSDT.csv") is None
    assert infer_timeframe("data_4h_and_1h.csv") is None
    assert infer_timeframe("data.csv") is None


def test_does_not_match_inside_longer_words():
    assert infer_pair("BTCUSDTX.csv") is None
    assert infer_timeframe("export14h.csv") is None
