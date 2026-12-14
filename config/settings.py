"""Central configuration. Add pairs or timeframes here; nothing else needs to change."""
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data_store"
UPLOADS_DIR = DATA_DIR / "uploads"          # byte-for-byte copies of every imported file
DB_PATH = DATA_DIR / "workstation.sqlite3"
LOG_DIR = BASE_DIR / "logs"

PAIRS = [
    "BTCUSDT", "ETHUSDT", "XRPUSDT", "ADAUSDT",
    "LINKUSDT", "SOLUSDT", "LTCUSDT", "XLMUSDT",
]

# Display label -> candle duration
TIMEFRAMES = {
    "15m": timedelta(minutes=15),
    "1H": timedelta(hours=1),
    "4H": timedelta(hours=4),
}

DEFAULT_SOURCE = "Binance"
DEFAULT_TIMEZONE = "UTC"
