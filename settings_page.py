"""Edit every analysis threshold. Saved to data_store/settings.json."""
from __future__ import annotations

from dataclasses import fields

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget)

from config.analysis_config import AnalysisConfig

CHOICES = {"base_timeframe": ["4H"], "decision_horizon": ["4h", "8h", "12h", "24h"]}
HELP = {
    "min_probability": "Probability the chosen side must reach on the decision horizon.",
    "min_edge": "Required gap between the chosen side and the opposite outcome.",
    "max_atr_pct": "Volatility cap. Above this ATR%, the decision is WAIT.",
    "min_samples": "Comparable historical setups needed before a probability is shown.",
    "sideways_k": "Band for SIDEWAYS, as a multiple of the bar's ATR%.",
    "require_all_timeframes": "If on, a missing 1H or 15m timeframe blocks a LONG/SHORT decision.",
    "fee": "Trading fee per side, as a fraction (0.001 = 0.1%).",
    "slippage": "Slippage per side, as a fraction.",
}


class SettingsPage(QWidget):
    def __init__(self, cfg: AnalysisConfig, on_save, parent=None):
        super().__init__(parent)
        self.on_save = on_save
        self.widgets: dict[str, object] = {}
        root = QVBoxLayout(self)
        form = QFormLayout()
        for f in fields(AnalysisConfig):
            value = getattr(cfg, f.name)
            if f.name in CHOICES:
                w = QComboBox()
                w.addItems(CHOICES[f.name])
                w.setCurrentText(str(value))
            elif isinstance(value, str):
                w = QLineEdit(value)
            elif isinstance(value, bool):
                w = QCheckBox()
                w.setChecked(value)
            elif isinstance(value, float):
                w = QDoubleSpinBox()
                w.setDecimals(4)
                w.setRange(-1000, 1000)
                w.setSingleStep(0.01)
                w.setValue(value)
            else:
                w = QSpinBox()
                w.setRange(0, 100000)
                w.setValue(int(value))
            if f.name in HELP:
                w.setToolTip(HELP[f.name])
            self.widgets[f.name] = w
            form.addRow(QLabel(f.name.replace("_", " ").capitalize()), w)
        root.addLayout(form)
        bar = QHBoxLayout()
        bar.addStretch()
        save = QPushButton("Save settings")
        save.clicked.connect(self._save)
        bar.addWidget(save)
        root.addLayout(bar)
        self.status = QLabel("")
        root.addWidget(self.status)
        root.addStretch()

    def current(self) -> AnalysisConfig:
        data = {}
        for name, w in self.widgets.items():
            if isinstance(w, QComboBox):
                data[name] = w.currentText()
            elif isinstance(w, QLineEdit):
                data[name] = w.text().strip()
            elif isinstance(w, QCheckBox):
                data[name] = w.isChecked()
            elif isinstance(w, QDoubleSpinBox):
                data[name] = w.value()
            else:
                data[name] = w.value()
        return AnalysisConfig.from_dict(data)

    def _save(self) -> None:
        cfg = self.current()
        cfg.save()
        self.on_save(cfg)
        self.status.setText("Saved. Run analysis again to apply the new thresholds.")
