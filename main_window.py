"""Main window: all pages. Settings are loaded once and shared by every page."""
from PySide6.QtWidgets import QMainWindow, QTabWidget

from config.analysis_config import AnalysisConfig
from config.settings import DB_PATH
from gui.backtest_lab import BacktestLabView
from gui.coin_analysis import CoinAnalysisView
from gui.dashboard import DashboardView
from gui.dataset_manager import DatasetManagerView
from gui.settings_page import SettingsPage


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Crypto Workstation")
        self.resize(1400, 900)
        self.cfg = AnalysisConfig.load()

        tabs = QTabWidget()
        provider = lambda: self.cfg
        self.dashboard = DashboardView(DB_PATH, provider)
        self.coin = CoinAnalysisView(DB_PATH, provider)
        self.backtest = BacktestLabView(DB_PATH, provider)
        self.datasets = DatasetManagerView(DB_PATH)
        self.settings = SettingsPage(self.cfg, self._on_settings)
        self.datasets.data_changed.connect(self.dashboard.run_analysis)

        tabs.addTab(self.dashboard, "Scanner")
        tabs.addTab(self.coin, "Coin Analysis")
        tabs.addTab(self.backtest, "Backtesting Lab")
        tabs.addTab(self.datasets, "Datasets")
        tabs.addTab(self.settings, "Settings")
        self.setCentralWidget(tabs)
        self.statusBar().showMessage(f"Database: {DB_PATH}")

    def _on_settings(self, cfg: AnalysisConfig) -> None:
        self.cfg = cfg
        self.dashboard.run_analysis()
