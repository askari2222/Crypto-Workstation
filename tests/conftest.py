import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

REAL_FILE = Path("/mnt/user-data/uploads/binance_api_XLMUSDT_4h_Excel.csv")


@pytest.fixture
def tmp_db(tmp_path):
    from data.database import Database
    db = Database(tmp_path / "test.sqlite3")
    yield db
    db.close()


@pytest.fixture
def uploads(tmp_path):
    return tmp_path / "uploads"


def write_csv(path, text):
    path.write_text(text, encoding="utf-8")
    return path
