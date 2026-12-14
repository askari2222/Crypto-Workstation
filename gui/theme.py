"""Dark trading-terminal styling and the colour convention from the spec."""

COLOURS = {
    "green": "#2ecc71",   # bullish / loaded / ready
    "red": "#e74c3c",     # bearish
    "grey": "#8b96a5",    # neutral / missing
    "amber": "#f0b429",   # caution / partial / insufficient data
}

APP_STYLESHEET = """
QWidget { background-color: #0f1216; color: #d7dde5; font-size: 13px; }
QTabWidget::pane { border: 1px solid #1f2630; }
QTabBar::tab { background: #161b22; padding: 8px 18px; border: 1px solid #1f2630; }
QTabBar::tab:selected { background: #1f2630; color: #ffffff; }
QPushButton { background: #1f2a36; border: 1px solid #2c3a4b; padding: 6px 14px; border-radius: 4px; }
QPushButton:hover { background: #26344a; }
QPushButton:disabled { color: #5c6673; }
QLineEdit, QComboBox, QPlainTextEdit { background: #151a21; border: 1px solid #2c3a4b; padding: 4px; border-radius: 3px; }
QTableWidget { background: #0f1216; gridline-color: #1f2630; selection-background-color: #26344a; }
QHeaderView::section { background: #161b22; color: #8b96a5; padding: 6px; border: none; border-bottom: 1px solid #1f2630; }
QStatusBar { color: #8b96a5; }
"""
