from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QCoreApplication
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from app import APP_NAME, __version__
from app.context import AppContext
from app.ui.main_window import MainWindow
from app.ui.theme import apply_theme


def main() -> int:
    QCoreApplication.setOrganizationName("DongyingWaterSoil")
    QCoreApplication.setApplicationName(APP_NAME)
    QCoreApplication.setApplicationVersion(__version__)
    app = QApplication(sys.argv)
    icon = Path(__file__).parent / "resources" / "app.png"
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    apply_theme(app)
    try:
        context = AppContext()
        window = MainWindow(context)
        window.show()
        return app.exec()
    except Exception as exc:
        QMessageBox.critical(None, "启动失败", f"平台无法启动：{exc}")
        raise


if __name__ == "__main__":
    raise SystemExit(main())
