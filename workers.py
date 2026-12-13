"""Background import worker so the window never freezes during large files."""
from __future__ import annotations

import logging

from PySide6.QtCore import QThread, Signal

from data.data_loader import ColumnMappingError
from data.database import Database
from data.ingest import import_dataset

log = logging.getLogger(__name__)


class ImportWorker(QThread):
    item_done = Signal(str, object)           # file path, ImportSummary
    item_failed = Signal(str, str)            # file path, message
    mapping_needed = Signal(str, object, object)  # file path, file columns, missing fields

    def __init__(self, jobs: list[dict], db_path, parent=None):
        super().__init__(parent)
        self.jobs = jobs
        self.db_path = db_path

    def run(self) -> None:
        # SQLite connections must not cross threads, so the worker opens its own.
        db = Database(self.db_path)
        try:
            for job in self.jobs:
                path = job["file_path"]
                try:
                    summary = import_dataset(db, **job)
                    self.item_done.emit(path, summary)
                except ColumnMappingError as exc:
                    self.mapping_needed.emit(path, exc.columns, exc.missing)
                except Exception as exc:  # report and continue with the next file
                    log.exception("Import failed for %s", path)
                    self.item_failed.emit(path, str(exc))
        finally:
            db.close()


class TaskWorker(QThread):
    """Runs any callable off the GUI thread and reports the result or the error."""
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn

    def run(self) -> None:
        try:
            self.done.emit(self.fn())
        except Exception as exc:
            log.exception("Background task failed")
            self.failed.emit(str(exc))
