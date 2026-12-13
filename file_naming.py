"""Infer pair and timeframe from a filename, e.g. 'binance_api_XLMUSDT_4h_Excel.csv'.

Returns None when the name is missing or ambiguous, so the user must choose explicitly.
"""
from __future__ import annotations

import re

from config.settings import PAIRS

_TF_ALIASES = {"15m": "15m", "15min": "15m", "60m": "1H", "1h": "1H", "240m": "4H", "4h": "4H"}
_TF_RE = re.compile(r"(?<![A-Za-z0-9])(15min|15m|60m|1h|240m|4h)(?![A-Za-z0-9])", re.IGNORECASE)


def infer_pair(file_name: str) -> str | None:
    upper = file_name.upper()
    found = {p for p in PAIRS if re.search(rf"(?<![A-Z0-9]){p}(?![A-Z0-9])", upper)}
    return found.pop() if len(found) == 1 else None


def infer_timeframe(file_name: str) -> str | None:
    found = {_TF_ALIASES[m.group(1).lower()] for m in _TF_RE.finditer(file_name)}
    return found.pop() if len(found) == 1 else None
