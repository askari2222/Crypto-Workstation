"""Detailed page for one pair: chart, timeframes, indicators, probabilities, decision, risk, explanation."""
from __future__ import annotations

import matplotlib
matplotlib.use("QtAgg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.patches import Rectangle
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
                               QPlainTextEdit, QPushButton, QScrollArea, QTableWidget, QVBoxLayout, QWidget)

from analysis.pipeline import analyse_pair
from config.settings import PAIRS, TIMEFRAMES
from data.database import Database
from gui.common import DECISION_COLOUR, TREND_COLOUR, num, pct, text_item
from gui.dashboard import utc_now
from gui.theme import COLOURS
from gui.workers import TaskWorker

BG = "#0f1216"
GRID = "#1f2630"
TEXT = "#d7dde5"


def _table(headers: list[str], rows: int) -> QTableWidget:
    t = QTableWidget(rows, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(QTableWidget.NoEditTriggers)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    t.setMinimumHeight(48 + 30 * max(rows, 1))
    t.setMaximumHeight(48 + 30 * max(rows, 1))
    return t


class CoinAnalysisView(QWidget):
    def __init__(self, db_path, cfg_provider, parent=None):
        super().__init__(parent)
        self.db_path = db_path
        self.cfg_provider = cfg_provider
        self._task: TaskWorker | None = None
        self.pa = None

        inner = QWidget()
        root = QVBoxLayout(inner)
        top = QHBoxLayout()
        self.pair_box = QComboBox()
        self.pair_box.addItems(PAIRS)
        self.pair_box.setCurrentText("XLMUSDT")
        go = QPushButton("Analyse")
        go.clicked.connect(self.load)
        self.headline = QLabel("Choose a pair and press Analyse.")
        self.headline.setStyleSheet("font-size: 16px; font-weight: 600;")
        top.addWidget(QLabel("Pair"))
        top.addWidget(self.pair_box)
        top.addWidget(go)
        top.addSpacing(20)
        top.addWidget(self.headline, 1)
        root.addLayout(top)

        mid = QHBoxLayout()
        self.figure = plt.figure(figsize=(7, 4), facecolor=BG)
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.canvas.setMinimumHeight(380)
        mid.addWidget(self.canvas, 3)
        self.explanation = QPlainTextEdit()
        self.explanation.setReadOnly(True)
        mid.addWidget(self.explanation, 2)
        root.addLayout(mid)

        grid = QGridLayout()
        self.tf_table = _table(["Timeframe", "Status", "Bias", "Score", "Source", "Last candle", "Structure", "Sweep", "Divergence"], 3)
        self.prob_table = _table(["Horizon", "Matches", "UP", "DOWN", "SIDEWAYS", "Median", "Exp. up",
                                  "Exp. down", "Out-of-sample vs baseline"], 4)
        self.risk_table = _table(["Side", "Entry", "Stop", "Target 1", "Target 2", "R:R", "Approx. EV"], 2)
        self.ind_table = _table(["Indicator", "Value"], 9)
        grid.addWidget(QLabel("Timeframes"), 0, 0)
        grid.addWidget(self.tf_table, 1, 0)
        grid.addWidget(QLabel("Probability forecast (historical comparable setups on 4H)"), 2, 0)
        grid.addWidget(self.prob_table, 3, 0)
        grid.addWidget(QLabel("Hypothetical trade plans (analytical only)"), 4, 0)
        grid.addWidget(self.risk_table, 5, 0)
        grid.addWidget(QLabel("Indicators on 4H"), 0, 1)
        grid.addWidget(self.ind_table, 1, 1)
        self.decision_label = QLabel("")
        self.decision_label.setWordWrap(True)
        grid.addWidget(QLabel("Decision"), 2, 1)
        grid.addWidget(self.decision_label, 3, 1, 3, 1)
        root.addLayout(grid)
        root.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(inner)
        outer = QVBoxLayout(self)
        outer.addWidget(scroll)

    # ---- loading ---------------------------------------------------------
    def load(self) -> None:
        if self._task is not None and self._task.isRunning():
            return
        pair = self.pair_box.currentText()
        cfg = self.cfg_provider()
        now = utc_now()
        self.headline.setText(f"Analysing {pair}…")
        self._task = TaskWorker(lambda: self._analyse(pair, cfg, now), self)
        self._task.done.connect(self._show)
        self._task.failed.connect(lambda m: self.headline.setText(f"Analysis failed: {m}"))
        self._task.start()

    def _analyse(self, pair, cfg, now):
        db = Database(self.db_path)
        try:
            return analyse_pair(db, pair, cfg, now)
        finally:
            db.close()

    # ---- rendering -------------------------------------------------------
    def _show(self, pa) -> None:
        self.pa = pa
        d = pa.decision
        bias = d.get("bias", "WAIT")
        price = "n/a" if pa.price != pa.price else f"{pa.price:.6g}"
        self.headline.setTextFormat(Qt.RichText)
        self.headline.setText(
            f'{pa.pair}  <span style="color:{TEXT}">{price}</span>  '
            f'<span style="color:{DECISION_COLOUR.get(bias, COLOURS["amber"])}">{bias}</span>'
        )

        self._fill_tf(pa)
        self._fill_probs(pa)
        self._fill_risk(pa)
        self._fill_indicators(pa)
        self._draw(pa)
        self.decision_label.setText(self._decision_text(pa))
        self.explanation.setPlainText(pa.explanation)

    def _fill_tf(self, pa) -> None:
        for r, tf in enumerate(TIMEFRAMES):
            s = pa.summaries.get(tf)
            info = pa.tf_info.get(tf, {})
            if s is None or not s.loaded:
                vals = [tf, "Missing", "Missing", "", "", "", "", "", ""]
                colours = [None, COLOURS["amber"], COLOURS["amber"], None, None, None, None, None, None]
            else:
                vals = [tf, "Loaded", s.bias, f"{s.score:+d}", info.get("source", ""), s.end_ts,
                        s.structure_event or "—", s.sweep or "—", s.divergence or "—"]
                colours = [None, None, TREND_COLOUR.get(s.bias), None, None, None, None, None, None]
            for c, (v, col) in enumerate(zip(vals, colours)):
                self.tf_table.setItem(r, c, text_item(v, col))

    def _fill_probs(self, pa) -> None:
        for r, (name, fc) in enumerate(pa.forecasts.items()):
            if fc.status != "OK":
                vals = [name, f"{fc.n} (need more)", "INSUFFICIENT DATA", "", "", "", "", "", ""]
                cols = [None, COLOURS["amber"]] + [COLOURS["amber"]] + [None] * 6
            else:
                oos = (f"{pct(fc.oos_accuracy)} vs {pct(fc.oos_baseline)}"
                       if fc.oos_n else "n/a")
                vals = [name, str(fc.n), pct(fc.p_up), pct(fc.p_down), pct(fc.p_sideways),
                        f"{fc.median_return:+.2%}", f"{fc.expected_up_move:+.2%}",
                        f"-{fc.expected_down_move:.2%}", oos]
                cols = [None, None, COLOURS["green"], COLOURS["red"], COLOURS["grey"]] + [None] * 4
            for c, (v, col) in enumerate(zip(vals, cols)):
                self.prob_table.setItem(r, c, text_item(v, col))

    def _fill_risk(self, pa) -> None:
        if not pa.risk:
            return
        for r, side in enumerate(("long", "short")):
            p = pa.risk[side]
            ev = p["expected_value_pct"]
            vals = [side.upper(), num(p["entry"]), num(p["stop"]), num(p["target1"]), num(p["target2"]),
                    f"{p['risk_reward']:.2f}", "n/a" if ev != ev else f"{ev:+.2f}%"]
            for c, v in enumerate(vals):
                self.risk_table.setItem(r, c, text_item(v))

    def _fill_indicators(self, pa) -> None:
        f = pa.features
        if f is None:
            self.ind_table.setRowCount(0)
            return
        last = f.iloc[-1]
        items = [
            ("EMA 20 / 50", f"{last['ema20']:.6g} / {last['ema50']:.6g}"),
            ("Supertrend", f"{'bullish' if last['st_dir'] == 1 else 'bearish'} (line {last['st_line']:.6g})"),
            ("RSI 14", f"{last['rsi14']:.1f}"),
            ("MACD histogram", f"{last['macd_hist']:+.6g}"),
            ("ADX 14", f"{last['adx14']:.1f}"),
            ("ATR 14 (% of price)", f"{last['atr_pct']:.2%}"),
            ("Relative volume", f"{last['rel_vol']:.2f}x"),
            ("Historical volatility (annual)", f"{last['hist_vol']:.1%}"),
            ("Last swing high / low", f"{last['last_swing_high']:.6g} / {last['last_swing_low']:.6g}"),
        ]
        self.ind_table.setRowCount(len(items))
        for r, (k, v) in enumerate(items):
            self.ind_table.setItem(r, 0, text_item(k, center=False))
            self.ind_table.setItem(r, 1, text_item(v))

    def _decision_text(self, pa) -> str:
        d = pa.decision
        lines = [f"Bias: {d.get('bias', 'WAIT')} (horizon {d.get('horizon', '')})."]
        if d.get("reasons_for"):
            lines.append("Supporting: " + "; ".join(d["reasons_for"]) + ".")
        if d.get("reasons_against"):
            lines.append("Against / not met: " + "; ".join(d["reasons_against"]) + ".")
        if d.get("invalidation"):
            lines.append("Invalidation: " + " ".join(d["invalidation"]))
        return "\n".join(lines)

    def _draw(self, pa) -> None:
        self.figure.clear()
        ax = self.figure.add_subplot(111, facecolor=BG)
        f = pa.features
        if f is None or f.empty:
            ax.text(0.5, 0.5, "No 4H chart: data missing", color=TEXT, ha="center", transform=ax.transAxes)
            self.canvas.draw()
            return
        d = f.tail(120).reset_index(drop=True)
        up, dn = COLOURS["green"], COLOURS["red"]
        for i, row in d.iterrows():
            colour = up if row["close"] >= row["open"] else dn
            ax.plot([i, i], [row["low"], row["high"]], color=colour, lw=1)
            lo, hi = min(row["open"], row["close"]), max(row["open"], row["close"])
            ax.add_patch(Rectangle((i - 0.35, lo), 0.7, max(hi - lo, 1e-12), color=colour))
        ax.plot(d.index, d["ema20"], color="#58a6ff", lw=1, label="EMA 20")
        ax.plot(d.index, d["ema50"], color="#d29922", lw=1, label="EMA 50")
        ax.plot(d.index, d["st_line"], color="#a371f7", lw=1, ls="--", label="Supertrend")
        for z in pa.zones[:6]:
            colour = dn if z["type"] == "resistance" else up
            ax.axhline(z["level"], color=colour, lw=0.8, ls=":", alpha=0.7)
        ax.set_title(f"{pa.pair} 4H, last 120 closed candles", color=TEXT, fontsize=9, pad=6)
        ax.tick_params(colors=TEXT, labelsize=8)
        for spine in ax.spines.values():
            spine.set_color(GRID)
        ax.grid(color=GRID, lw=0.5, alpha=0.6)
        ax.legend(facecolor=BG, edgecolor=GRID, labelcolor=TEXT, fontsize=7, loc="lower left", ncol=3)
        ax.set_xticks([])
        self.figure.subplots_adjust(left=0.1, right=0.98, top=0.9, bottom=0.06)
        self.canvas.draw()
