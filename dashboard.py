"""Scanner dashboard: all pairs, current analysis, live sync, sorting."""
from __future__ import annotations

from datetime import datetime, timezone

from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QHeaderView, QLabel, QPlainTextEdit,
                               QPushButton, QTableWidget, QVBoxLayout, QWidget)

from analysis.pipeline import RANK_KEYS, analyse_all, rank
from config.analysis_config import AnalysisConfig
from config.settings import PAIRS
from data.exchange_api import sync_all
from gui.common import DECISION_COLOUR, NumItem, TREND_COLOUR, num, pct, text_item
from gui.theme import COLOURS
from gui.workers import TaskWorker

HEADERS = ["Pair", "Price", "4H", "1H", "15m", "Bullish %", "Bearish %", "Sideways %",
           "Decision", "Alignment", "ADX", "R:R", "Data", "Last candle (UTC)"]


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class DashboardView(QWidget):
    def __init__(self, db_path, cfg_provider, parent=None):
        super().__init__(parent)
        self.db_path = db_path
        self.cfg_provider = cfg_provider          # callable returning the current AnalysisConfig
        self.rows: list[dict] = []
        self._task: TaskWorker | None = None
        self._analyses: dict = {}

        layout = QVBoxLayout(self)
        bar = QHBoxLayout()
        self.rank_box = QComboBox()
        self.rank_box.addItems(list(RANK_KEYS))
        self.rank_box.currentTextChanged.connect(lambda _: self._fill())
        self.analyse_btn = QPushButton("Run analysis")
        self.analyse_btn.clicked.connect(self.run_analysis)
        self.sync_btn = QPushButton("Sync live data from Binance")
        self.sync_btn.clicked.connect(self.sync_live)
        bar.addWidget(QLabel("Sort by"))
        bar.addWidget(self.rank_box)
        bar.addStretch()
        bar.addWidget(self.sync_btn)
        bar.addWidget(self.analyse_btn)
        layout.addLayout(bar)

        self.table = QTableWidget(len(PAIRS), len(HEADERS))
        self.table.setHorizontalHeaderLabels(HEADERS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        layout.addWidget(self.table)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(140)
        layout.addWidget(self.log)

        legend = QLabel(
            f'<span style="color:{COLOURS["green"]}">LONG BIAS</span> · '
            f'<span style="color:{COLOURS["red"]}">SHORT BIAS</span> · '
            f'<span style="color:{COLOURS["grey"]}">WAIT</span> · '
            f'<span style="color:{COLOURS["amber"]}">Missing / insufficient data</span>. '
            "Probabilities are historical frequencies for comparable setups, not predictions."
        )
        layout.addWidget(legend)
        self._fill_placeholder()

    def _fill_placeholder(self) -> None:
        for r, pair in enumerate(PAIRS):
            self.table.setItem(r, 0, text_item(pair, center=False))
            for c in range(1, len(HEADERS)):
                self.table.setItem(r, c, text_item("—"))

    # ---- actions ---------------------------------------------------------
    def run_analysis(self) -> None:
        if self._busy():
            return
        cfg = self.cfg_provider()
        now = utc_now()
        self._log(f"Running analysis at {now:%Y-%m-%d %H:%M} UTC…")
        self._start(lambda: analyse_all(self.db_path, cfg, now), self._on_analysis)

    def sync_live(self) -> None:
        if self._busy():
            return
        now = utc_now()
        self._log("Syncing live Binance data (closed candles only)…")
        self._start(lambda: sync_all(self.db_path, now), self._on_sync)

    def _on_sync(self, results) -> None:
        for r in results:
            if r.status == "Error":
                self._log(f"✗ {r.pair} {r.timeframe}: {r.message}")
            else:
                self._log(f"{r.pair} {r.timeframe}: {r.status}. {r.message}")
        self.run_analysis()

    def _on_analysis(self, analyses) -> None:
        self.rows = [pa.scanner_row() for pa in analyses.values()]
        self._analyses = analyses
        self._fill()
        self._log("Analysis updated.")

    def _start(self, fn, on_done) -> None:
        self._task = TaskWorker(fn, self)
        self._task.done.connect(on_done)
        self._task.failed.connect(lambda msg: self._log(f"✗ {msg}"))
        self._set_busy(True)
        self._task.finished.connect(lambda: self._set_busy(False))
        self._task.start()

    def _busy(self) -> bool:
        if self._task is not None and self._task.isRunning():
            self._log("Already running. Wait for the current task to finish.")
            return True
        return False

    def _set_busy(self, busy: bool) -> None:
        self.analyse_btn.setEnabled(not busy)
        self.sync_btn.setEnabled(not busy)

    # ---- rendering -------------------------------------------------------
    def _fill(self) -> None:
        if not self.rows:
            return
        ordered = rank(self.rows, self.rank_box.currentText())
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(ordered))
        for r, row in enumerate(ordered):
            self.table.setItem(r, 0, text_item(row["pair"], center=False))
            self.table.setItem(r, 1, NumItem(num(row["price"]), row["price"]))
            for c, key in ((2, "trend_4h"), (3, "trend_1h"), (4, "trend_15m")):
                self.table.setItem(r, c, text_item(row[key], TREND_COLOUR.get(row[key])))
            self.table.setItem(r, 5, NumItem(pct(row["bullish"]), row["bullish"]))
            self.table.setItem(r, 6, NumItem(pct(row["bearish"]), row["bearish"]))
            self.table.setItem(r, 7, NumItem(pct(row["sideways"]), row["sideways"]))
            decision = row["decision"]
            colour = DECISION_COLOUR.get(decision, COLOURS["amber"])
            self.table.setItem(r, 8, text_item(decision, colour))
            self.table.setItem(r, 9, NumItem(f"{row['alignment']:+.2f}", row["alignment"]))
            self.table.setItem(r, 10, NumItem(num(row["adx"], "{:.1f}"), row["adx"]))
            self.table.setItem(r, 11, NumItem(num(row["risk_reward"], "{:.2f}"), row["risk_reward"]))
            status_colour = COLOURS["green"] if row["data_status"] == "Ready" else (
                COLOURS["amber"] if row["data_status"] == "Partial" else COLOURS["grey"])
            self.table.setItem(r, 12, text_item(row["data_status"], status_colour))
            self.table.setItem(r, 13, text_item(row["price_ts"] or "—"))
        self.table.setSortingEnabled(True)

    def _log(self, text: str) -> None:
        self.log.appendPlainText(text)
