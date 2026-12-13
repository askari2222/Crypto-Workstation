"""Small shared widgets and helpers."""
from __future__ import annotations

import math

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QTableWidgetItem

from gui.theme import COLOURS

DECISION_COLOUR = {
    "LONG BIAS": COLOURS["green"],
    "SHORT BIAS": COLOURS["red"],
    "WAIT": COLOURS["grey"],
}
TREND_COLOUR = {"Bullish": COLOURS["green"], "Bearish": COLOURS["red"],
                "Neutral": COLOURS["grey"], "Missing": COLOURS["amber"]}


class NumItem(QTableWidgetItem):
    """Table item that sorts by its numeric value, not its text."""

    def __init__(self, text: str, value: float | None):
        super().__init__(text)
        self._value = value if value is not None and not (isinstance(value, float) and math.isnan(value)) else -1e18
        self.setTextAlignment(Qt.AlignCenter)

    def __lt__(self, other):
        if isinstance(other, NumItem):
            return self._value < other._value
        return super().__lt__(other)


def text_item(text: str, colour: str | None = None, center: bool = True) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    if center:
        item.setTextAlignment(Qt.AlignCenter)
    if colour:
        item.setForeground(QColor(colour))
    return item


def pct(x) -> str:
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.1%}"


def num(x, fmt="{:.6g}") -> str:
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else fmt.format(x)
