from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app.context import AppContext
from app.ui.main_window import MainWindow
from app.ui.theme import apply_theme


def test_all_fifteen_pages_open(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DYSWC_DATA_DIR", str(tmp_path / "ui-data"))
    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    context = AppContext()
    window = MainWindow(context)
    window.show()
    assert window.navigation.count() == 15
    assert window.stack.count() == 15
    assert window.project_combo.count() == 2
    for row in range(15):
        window.navigation.setCurrentRow(row)
        app.processEvents()
        assert window.stack.currentIndex() == row
    if os.environ.get("DYSWC_SCREENSHOT"):
        window.navigation.setCurrentRow(0)
        app.processEvents()
        window.grab().save(os.environ["DYSWC_SCREENSHOT"])
    window.close()
    app.processEvents()
