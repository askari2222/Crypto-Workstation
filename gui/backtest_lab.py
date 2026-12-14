"""Backtesting Lab: choose conditions, run a rule-based simulation, read the metrics."""
from __future__ import annotations

from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QHeaderView, QLabel, QListWidget,
                               QListWidgetItem, QPushButton, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget, QMessageBox)
from PySide6.QtCore import Qt

from backtesting.simulator import CONDITIONS, Rules, run
from config.settings import PAIRS
from data.database import Database
from gui.common import pct
from gui.workers import TaskWorker

METRICS = [("Trades", "trades", "{:d}"), ("Win rate", "win_rate", "pct"), ("Average win", "avg_win", "pct"),
           ("Average loss", "avg_loss", "pct"), ("Profit factor", "profit_factor", "{:.2f}"),
           ("Expectancy per trade", "expectancy", "pct"), ("Total return", "total_return", "pct"),
           ("Max drawdown", "max_drawdown", "pct"), ("Avg holding (bars)", "avg_hold_bars", "{:.1f}"),
           ("Stops / targets / time exits", None, None)]


class BacktestLabView(QWidget):
    def __init__(self, db_path, cfg_provider, parent=None):
        super().__init__(parent)
        self.db_path = db_path
        self.cfg_provider = cfg_provider
        self._task: TaskWorker | None = None

        root = QVBoxLayout(self)
        top = QHBoxLayout()
        self.pair_box = QComboBox()
        self.pair_box.addItems(PAIRS)
        self.pair_box.setCurrentText("XLMUSDT")
        self.direction = QComboBox()
        self.direction.addItems(["long", "short"])
        self.run_btn = QPushButton("Run backtest")
        self.run_btn.clicked.connect(self.run_test)
        top.addWidget(QLabel("Pair (4H history)"))
        top.addWidget(self.pair_box)
        top.addWidget(QLabel("Direction"))
        top.addWidget(self.direction)
        top.addStretch()
        top.addWidget(self.run_btn)
        root.addLayout(top)

        root.addWidget(QLabel("Entry conditions (all selected must be true on a closed bar; entry on the next open):"))
        self.conditions = QListWidget()
        for name in CONDITIONS:
            item = QListWidgetItem(name)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked)
            self.conditions.addItem(item)
        self.conditions.setMaximumHeight(200)
        root.addWidget(self.conditions)

        self.results = QTableWidget(len(METRICS), 5)
        self.results.setHorizontalHeaderLabels(["Metric", "All history", "In-sample", "Out-of-sample", "Trending regime (ADX > 25)"])
        self.results.verticalHeader().setVisible(False)
        self.results.setEditTriggers(QTableWidget.NoEditTriggers)
        self.results.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        root.addWidget(self.results)

        self.note = QLabel(
            "Rules: signals use closed bars only; entry at next open; stop and target from ATR; "
            "fee and slippage on both sides; if stop and target touch in one bar, the stop is assumed first. "
            "Buy-and-hold benchmark is shown below. Past results do not predict future results."
        )
        self.note.setWordWrap(True)
        root.addWidget(self.note)
        self.benchmark = QLabel("")
        root.addWidget(self.benchmark)
        root.addStretch()

    def selected(self) -> list[str]:
        return [self.conditions.item(i).text() for i in range(self.conditions.count())
                if self.conditions.item(i).checkState() == Qt.Checked]

    def run_test(self) -> None:
        conds = self.selected()
        if not conds:
            QMessageBox.information(self, "No conditions", "Tick at least one entry condition.")
            return
        if self._task is not None and self._task.isRunning():
            return
        cfg = self.cfg_provider()
        rules = Rules(conditions=conds, direction=self.direction.currentText(), stop_atr=cfg.stop_atr,
                      target_atr=cfg.target2_atr, max_hold_bars=12, fee=cfg.fee, slippage=cfg.slippage,
                      train_fraction=cfg.train_fraction)
        pair = self.pair_box.currentText()
        self.benchmark.setText("Running…")

        def work():
            db = Database(self.db_path)
            try:
                df = db.load_candles(pair, "4H", "Binance")
            finally:
                db.close()
            if df.empty:
                raise RuntimeError(f"No 4H history for {pair}. Import a 4H dataset first.")
            return run(df, rules)

        self._task = TaskWorker(work, self)
        self._task.done.connect(self._show)
        self._task.failed.connect(lambda m: self.benchmark.setText(f"✗ {m}"))
        self._task.start()

    def _show(self, res) -> None:
        sections = [res["all"], res["in_sample"], res["out_of_sample"],
                    res["by_regime"]["trending"]]
        for r, (label, key, fmt) in enumerate(METRICS):
            self.results.setItem(r, 0, QTableWidgetItem(label))
            for c, sec in enumerate(sections, start=1):
                if sec.get("trades", 0) == 0:
                    text = "no trades"
                elif key is None:
                    text = f"{sec['stops']} / {sec['targets']} / {sec['time_exits']}"
                else:
                    v = sec[key]
                    text = pct(v) if fmt == "pct" else (str(v) if fmt == "{:d}" else fmt.format(v))
                self.results.setItem(r, c, QTableWidgetItem(text))
        bh = res["buy_and_hold"]
        self.benchmark.setText(
            f"Buy-and-hold over the same period: {pct(bh)}. Signals on this pair: {res['signal_bars']} closed bars. "
            "The trending column counts only trades entered while ADX was above 25."
        )
