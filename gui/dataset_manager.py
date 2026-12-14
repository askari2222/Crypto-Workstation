"""Import queue: each file gets its own pair, timeframe and source before anything is stored."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMessageBox, QPlainTextEdit, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from config.settings import DEFAULT_SOURCE, DEFAULT_TIMEZONE, PAIRS, TIMEFRAMES
from data.database import Database
from data.file_naming import infer_pair, infer_timeframe
from gui.mapping_dialog import MappingDialog
from gui.theme import COLOURS
from gui.workers import ImportWorker

CHOOSE = "— choose —"


class DatasetManagerView(QWidget):
    data_changed = Signal()

    def __init__(self, db_path, parent=None):
        super().__init__(parent)
        self.db_path = db_path
        self._worker: ImportWorker | None = None
        self._jobs_by_path: dict[str, dict] = {}
        self._pending_mapping: list[tuple[str, list, list]] = []

        layout = QVBoxLayout(self)

        # Batch-wide settings (apply to every file in the queue).
        controls = QHBoxLayout()
        self.mode_box = QComboBox()
        self.mode_box.addItems(["append", "replace"])
        self.mode_box.setToolTip("append: add new candles, keep existing. "
                                 "replace: clear each target series and load the file.")
        self.tz_edit = QLineEdit(DEFAULT_TIMEZONE)
        self.tz_edit.setToolTip("Timezone of the file's timestamps, e.g. UTC or Asia/Singapore")
        self.tz_edit.setMaximumWidth(160)
        controls.addWidget(QLabel("Mode"))
        controls.addWidget(self.mode_box)
        controls.addWidget(QLabel("Timezone"))
        controls.addWidget(self.tz_edit)
        controls.addStretch()
        self.add_btn = QPushButton("Add files…")
        self.add_btn.clicked.connect(self._choose_files)
        self.remove_btn = QPushButton("Remove selected")
        self.remove_btn.clicked.connect(self._remove_selected)
        self.clear_btn = QPushButton("Clear queue")
        self.clear_btn.clicked.connect(self._clear_queue)
        self.import_btn = QPushButton("Import queue")
        self.import_btn.clicked.connect(self._import_queue)
        for btn in (self.add_btn, self.remove_btn, self.clear_btn, self.import_btn):
            controls.addWidget(btn)
        layout.addLayout(controls)

        layout.addWidget(QLabel("Import queue: check the pair, timeframe and source for each file before importing."))
        self.queue = QTableWidget(0, 5)
        self.queue.setHorizontalHeaderLabels(["File", "Pair", "Timeframe", "Source", "Check"])
        self.queue.verticalHeader().setVisible(False)
        self.queue.setSelectionBehavior(QTableWidget.SelectRows)
        self.queue.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.queue.setMinimumHeight(160)
        layout.addWidget(self.queue)

        layout.addWidget(QLabel("Stored datasets"))
        headers = ["Pair", "Timeframe", "Source", "Candles", "Start (UTC)", "End (UTC)", "Status", "Updated"]
        self.table = QTableWidget(0, len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        layout.addWidget(self.table)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(500)
        layout.addWidget(self.log)

        refresh = QPushButton("Refresh list")
        refresh.clicked.connect(self.refresh)
        layout.addWidget(refresh)
        self.refresh()

    # ---- queue -----------------------------------------------------------
    def _choose_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Choose historical datasets", "",
            "Market data (*.csv *.tsv *.xlsx *.xlsm *.xls);;All files (*)",
        )
        for path in paths:
            self._add_row(path)
        self._refresh_checks()

    def _add_row(self, path: str) -> None:
        if self._row_for_path(path) is not None:
            return
        name = Path(path).name
        row = self.queue.rowCount()
        self.queue.insertRow(row)

        file_item = QTableWidgetItem(name)
        file_item.setToolTip(path)
        file_item.setData(Qt.UserRole, path)
        self.queue.setItem(row, 0, file_item)

        pair_box = QComboBox()
        pair_box.addItem(CHOOSE)
        pair_box.addItems(PAIRS)
        pair_box.setCurrentText(infer_pair(name) or CHOOSE)

        tf_box = QComboBox()
        tf_box.addItem(CHOOSE)
        tf_box.addItems(list(TIMEFRAMES))
        tf_box.setCurrentText(infer_timeframe(name) or CHOOSE)

        source = QLineEdit(DEFAULT_SOURCE)

        for box in (pair_box, tf_box):
            box.currentTextChanged.connect(self._refresh_checks)
        source.textChanged.connect(self._refresh_checks)

        self.queue.setCellWidget(row, 1, pair_box)
        self.queue.setCellWidget(row, 2, tf_box)
        self.queue.setCellWidget(row, 3, source)
        self.queue.setItem(row, 4, QTableWidgetItem(""))

    def _row_for_path(self, path: str) -> int | None:
        for r in range(self.queue.rowCount()):
            if self.queue.item(r, 0).data(Qt.UserRole) == path:
                return r
        return None

    def _row_values(self, row: int) -> dict:
        return {
            "file_path": self.queue.item(row, 0).data(Qt.UserRole),
            "pair": self.queue.cellWidget(row, 1).currentText(),
            "timeframe": self.queue.cellWidget(row, 2).currentText(),
            "source": self.queue.cellWidget(row, 3).text().strip(),
        }

    def _problems(self) -> dict[int, str]:
        """Per-row problem text. An empty dict means the queue is ready."""
        problems: dict[int, str] = {}
        seen: dict[tuple, int] = {}
        for r in range(self.queue.rowCount()):
            v = self._row_values(r)
            if v["pair"] == CHOOSE or v["timeframe"] == CHOOSE:
                problems[r] = "Choose pair and timeframe"
                continue
            if not v["source"]:
                problems[r] = "Enter a source name"
                continue
            key = (v["pair"], v["timeframe"], v["source"])
            # Two files for one series only conflict in replace mode (the second would wipe the first).
            if key in seen and self.mode_box.currentText() == "replace":
                problems[r] = "Same series as another row"
                problems.setdefault(seen[key], "Same series as another row")
            seen.setdefault(key, r)
        return problems

    def _refresh_checks(self, *_) -> None:
        problems = self._problems()
        for r in range(self.queue.rowCount()):
            text, colour = ("Ready", COLOURS["green"]) if r not in problems else (problems[r], COLOURS["amber"])
            item = self.queue.item(r, 4)
            item.setText(text)
            item.setForeground(_qcolor(colour))

    def _remove_selected(self) -> None:
        for r in sorted({i.row() for i in self.queue.selectedIndexes()}, reverse=True):
            self.queue.removeRow(r)
        self._refresh_checks()

    def _clear_queue(self) -> None:
        self.queue.setRowCount(0)

    # ---- importing -------------------------------------------------------
    def _import_queue(self) -> None:
        if self.queue.rowCount() == 0:
            QMessageBox.information(self, "Nothing to import", "Add files to the queue first.")
            return
        problems = self._problems()
        if problems:
            lines = [f"{self.queue.item(r, 0).text()}: {msg}" for r, msg in sorted(problems.items())]
            QMessageBox.warning(self, "Fix these rows first", "\n".join(lines))
            return
        jobs = []
        for r in range(self.queue.rowCount()):
            jobs.append({**self._row_values(r),
                         "mode": self.mode_box.currentText(),
                         "overrides": None,
                         "source_timezone": self.tz_edit.text().strip() or "UTC"})
        self._clear_queue()
        self._start(jobs)

    def _start(self, jobs: list[dict]) -> None:
        if self._worker is not None and self._worker.isRunning():
            QMessageBox.information(self, "Busy", "An import is already running.")
            return
        for job in jobs:
            self._jobs_by_path[job["file_path"]] = job
        self._pending_mapping = []
        self.import_btn.setEnabled(False)
        self._worker = ImportWorker(jobs, self.db_path, self)
        self._worker.item_done.connect(self._on_done)
        self._worker.item_failed.connect(self._on_failed)
        self._worker.mapping_needed.connect(lambda p, cols, miss: self._pending_mapping.append((p, cols, miss)))
        self._worker.finished.connect(self._on_finished)
        self._log(f"Importing {len(jobs)} file(s)…")
        self._worker.start()

    def _on_done(self, path: str, summary) -> None:
        name = Path(path).name
        if summary.duplicate:
            self._log(f"{name}: {summary.message}")
        else:
            self._log(f"{name} → {summary.pair} {summary.timeframe} ({summary.source}): {summary.message}")
            for issue in summary.report.issues:
                self._log(f"    ⚠ {issue}")
            for warning in summary.load.warnings:
                self._log(f"    ⚠ {warning}")
        self.data_changed.emit()

    def _on_failed(self, path: str, message: str) -> None:
        self._log(f"✗ {Path(path).name}: {message}")

    def _on_finished(self) -> None:
        self.import_btn.setEnabled(True)
        retry_jobs = []
        for path, columns, missing in self._pending_mapping:
            dialog = MappingDialog(Path(path).name, columns, missing, self)
            if dialog.exec():
                retry_jobs.append({**self._jobs_by_path[path], "overrides": dialog.mapping()})
            else:
                self._log(f"{Path(path).name}: skipped (column mapping cancelled).")
        self._pending_mapping = []
        self.refresh()
        if retry_jobs:
            self._start(retry_jobs)

    # ---- listing ---------------------------------------------------------
    def refresh(self) -> None:
        db = Database(self.db_path)
        try:
            rows = db.list_datasets()
        finally:
            db.close()
        self.table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            values = [row["pair"], row["timeframe"], row["source"], f"{row['rows']:,}",
                      row["start_ts"], row["end_ts"], row["status"], row["updated_at"]]
            for c, value in enumerate(values):
                self.table.setItem(r, c, QTableWidgetItem(str(value)))

    def _log(self, text: str) -> None:
        self.log.appendPlainText(text)


def _qcolor(hex_code: str):
    from PySide6.QtGui import QColor
    return QColor(hex_code)
