from __future__ import annotations

import sys

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

COLORS = {
    "navy": "#123F4A", "navy_dark": "#0C3038", "teal": "#137C8B",
    "accent": "#D68C45", "background": "#F3F5F2", "surface": "#FFFFFF",
    "text": "#17383F", "muted": "#6C7E80", "border": "#DDE5E2",
    "success": "#347A5B", "warning": "#A66B24", "danger": "#B64B4B",
}

STYLE = """
QWidget { color: #17383F; font-size: 13px; }
QMainWindow, QWidget#AppRoot { background: #F3F5F2; }
QFrame#Sidebar { background: #123F4A; border: none; }
QLabel#Brand { color: white; font-size: 18px; font-weight: 600; }
QLabel#BrandSub { color: #A9C3C6; font-size: 11px; }
QListWidget#Navigation { background: transparent; border: none; outline: none; padding: 6px; }
QListWidget#Navigation::item { color: #C8D9DA; height: 38px; border-radius: 6px; padding-left: 12px; margin: 2px 4px; }
QListWidget#Navigation::item:hover { background: #1A4D58; color: white; }
QListWidget#Navigation::item:selected { background: #FFFFFF; color: #123F4A; font-weight: 600; }
QFrame#Topbar { background: white; border-bottom: 1px solid #DDE5E2; }
QLabel#PageTitle { font-size: 25px; font-weight: 600; color: #17383F; }
QLabel#PageSubtitle { color: #6C7E80; font-size: 12px; }
QLabel#SectionTitle { font-size: 16px; font-weight: 600; color: #17383F; }
QLabel#Muted { color: #6C7E80; }
QFrame#Card { background: white; border: 1px solid #DDE5E2; border-radius: 10px; }
QFrame#StatCard { background: white; border: 1px solid #DDE5E2; border-radius: 10px; }
QLabel#StatValue { font-size: 28px; font-weight: 600; color: #123F4A; }
QLabel#StatLabel { color: #6C7E80; font-size: 12px; }
QPushButton { background: white; border: 1px solid #CBD8D5; border-radius: 6px; padding: 7px 13px; min-height: 20px; }
QPushButton:hover { background: #F0F6F4; border-color: #137C8B; }
QPushButton:pressed { background: #E2EEEB; }
QPushButton:disabled { color: #9BA9A8; background: #F0F2F1; }
QPushButton#Primary { background: #137C8B; color: white; border-color: #137C8B; font-weight: 600; }
QPushButton#Primary:hover { background: #0E6976; }
QPushButton#Danger { color: #B64B4B; border-color: #E5C3C3; }
QLineEdit, QComboBox, QDateEdit, QSpinBox, QDoubleSpinBox, QTextEdit, QPlainTextEdit {
    background: white; border: 1px solid #CBD8D5; border-radius: 5px; padding: 6px; selection-background-color: #B9DFE2;
}
QLineEdit:focus, QComboBox:focus, QDateEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QTextEdit:focus { border-color: #137C8B; }
QTableWidget, QTableView { background: white; alternate-background-color: #F7F9F7; border: 1px solid #DDE5E2; border-radius: 6px; gridline-color: #E8EEEB; selection-background-color: #DDEDEA; selection-color: #17383F; }
QHeaderView::section { background: #EDF2F0; color: #425B60; border: none; border-bottom: 1px solid #DDE5E2; padding: 8px; font-weight: 600; }
QTabWidget::pane { border: 1px solid #DDE5E2; background: white; border-radius: 6px; }
QTabBar::tab { background: #E8EEEB; padding: 9px 18px; margin-right: 2px; color: #52696D; }
QTabBar::tab:selected { background: white; color: #137C8B; font-weight: 600; }
QProgressBar { border: 1px solid #DDE5E2; border-radius: 5px; background: #EDF1EF; text-align: center; }
QProgressBar::chunk { background: #137C8B; border-radius: 4px; }
QScrollArea { border: none; background: transparent; }
QToolTip { background: #123F4A; color: white; border: none; padding: 5px; }
"""


def apply_theme(app: QApplication) -> None:
    if sys.platform == "darwin":
        family = "PingFang SC"
    elif sys.platform == "win32":
        family = "Microsoft YaHei"
    else:
        family = "Noto Sans CJK SC"
    app.setFont(QFont(family, 10))
    app.setStyleSheet(STYLE)
    palette = app.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(COLORS["background"]))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(COLORS["teal"]))
    app.setPalette(palette)
