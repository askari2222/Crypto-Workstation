"""Manual column mapping, shown when automatic detection fails."""
from __future__ import annotations

from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel,
                               QMessageBox, QVBoxLayout)

from data.data_loader import detect_columns

NONE = "(none)"
FIELDS = ["timestamp", "date", "time", "open", "high", "low", "close", "volume"]
REQUIRED_PRICES = ["open", "high", "low", "close", "volume"]


class MappingDialog(QDialog):
    def __init__(self, file_name: str, columns: list[str], missing: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Map columns: {file_name}")
        self.columns = columns
        guess, _ = detect_columns(columns)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            f"Could not detect: {', '.join(missing)}.\n"
            "Choose the column for each field. Use either Timestamp, or Date and Time."
        ))
        form = QFormLayout()
        self.boxes: dict[str, QComboBox] = {}
        for name in FIELDS:
            box = QComboBox()
            box.addItem(NONE)
            box.addItems(columns)
            if name in guess:
                box.setCurrentText(guess[name])
            form.addRow(name.capitalize(), box)
            self.boxes[name] = box
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._validate_and_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def mapping(self) -> dict[str, str]:
        return {name: box.currentText() for name, box in self.boxes.items() if box.currentText() != NONE}

    def _validate_and_accept(self) -> None:
        m = self.mapping()
        missing = [f for f in REQUIRED_PRICES if f not in m]
        if "timestamp" not in m and not ("date" in m and "time" in m):
            missing.append("timestamp (or date and time)")
        if missing:
            QMessageBox.warning(self, "Incomplete mapping", "Still missing: " + ", ".join(missing))
            return
        self.accept()
