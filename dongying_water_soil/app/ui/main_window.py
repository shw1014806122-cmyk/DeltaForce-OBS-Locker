from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QMainWindow, QMessageBox, QStackedWidget, QStyle, QVBoxLayout, QWidget,
)

from app import __version__
from app.ui.pages.admin import ArchivePage, BusinessPage, KnowledgePage, ModelsPage, SettingsPage
from app.ui.pages.calculations import CalculationsPage
from app.ui.pages.deliverables import AcceptancePage, MonitoringPage, PlanBookPage, PlanTablePage
from app.ui.pages.diagnosis import DiagnosisPage
from app.ui.pages.mapping import MappingPage
from app.ui.pages.projects import DashboardPage, ProjectsPage
from app.ui.pages.review import ReviewPage
from app.ui.widgets import label


class MainWindow(QMainWindow):
    def __init__(self, context):
        super().__init__()
        self.context = context
        self.setWindowTitle("东营及周边油田水土保持智能专业平台")
        self.setMinimumSize(1280, 800)
        self.resize(1440, 920)
        root = QWidget()
        root.setObjectName("AppRoot")
        self.setCentralWidget(root)
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._sidebar())

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        right_layout.addWidget(self._topbar())
        self.stack = QStackedWidget()
        right_layout.addWidget(self.stack, 1)
        layout.addWidget(right, 1)
        self._pages()
        self._menus()
        self.statusBar().showMessage(f"本地数据库：{context.paths['database']}")
        self.navigation.currentRowChanged.connect(self.navigate)
        self.navigation.setCurrentRow(0)
        self.context.project_changed.connect(self.project_changed)
        self.context.data_changed.connect(self.refresh_current)
        self.project_combo_refresh()

    def _sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(210)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(12, 24, 12, 16)
        layout.setSpacing(4)
        layout.addWidget(label("东营油田水保", "Brand"))
        layout.addWidget(label("智能专业平台 · macOS", "BrandSub"))
        layout.addSpacing(16)
        self.navigation = QListWidget()
        self.navigation.setObjectName("Navigation")
        names = [
            "首页", "项目管理", "项目智能诊断", "方案书编制", "方案表编制", "监测编制", "验收编制",
            "专业计算", "CAD/GIS 数据", "AI 辅助审核", "法规与知识库", "AI 模型管理", "项目档案", "项目经营", "软件设置",
        ]
        icons = [
            QStyle.StandardPixmap.SP_ComputerIcon, QStyle.StandardPixmap.SP_DirHomeIcon,
            QStyle.StandardPixmap.SP_FileDialogContentsView, QStyle.StandardPixmap.SP_FileIcon,
            QStyle.StandardPixmap.SP_FileDialogDetailedView, QStyle.StandardPixmap.SP_BrowserReload,
            QStyle.StandardPixmap.SP_DialogApplyButton, QStyle.StandardPixmap.SP_CommandLink,
            QStyle.StandardPixmap.SP_DesktopIcon, QStyle.StandardPixmap.SP_MessageBoxInformation,
            QStyle.StandardPixmap.SP_FileDialogInfoView, QStyle.StandardPixmap.SP_DriveNetIcon,
            QStyle.StandardPixmap.SP_DirIcon, QStyle.StandardPixmap.SP_ArrowUp,
            QStyle.StandardPixmap.SP_DialogHelpButton,
        ]
        for name, icon in zip(names, icons):
            item = QListWidgetItem(self.style().standardIcon(icon), name)
            self.navigation.addItem(item)
        layout.addWidget(self.navigation, 1)
        layout.addWidget(label(f"本地单机版  V{__version__}", "BrandSub"))
        return sidebar

    def _topbar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("Topbar")
        bar.setFixedHeight(70)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(28, 10, 28, 10)
        text = QVBoxLayout()
        text.addWidget(label("本地项目生产工作台", "SectionTitle"))
        text.addWidget(label("原始资料只读 · 计算双重复核 · 在线上传人工确认", "Muted"))
        layout.addLayout(text)
        layout.addStretch()
        layout.addWidget(label("当前项目", "Muted"))
        self.project_combo = QComboBox()
        self.project_combo.setMinimumWidth(330)
        self.project_combo.currentIndexChanged.connect(self.select_project)
        layout.addWidget(self.project_combo)
        return bar

    def _pages(self) -> None:
        self.pages = [
            DashboardPage(self.context), ProjectsPage(self.context), DiagnosisPage(self.context),
            PlanBookPage(self.context), PlanTablePage(self.context), MonitoringPage(self.context),
            AcceptancePage(self.context), CalculationsPage(self.context), MappingPage(self.context),
            ReviewPage(self.context), KnowledgePage(self.context), ModelsPage(self.context),
            ArchivePage(self.context), BusinessPage(self.context), SettingsPage(self.context),
        ]
        for page in self.pages:
            self.stack.addWidget(page)
        self.pages[0].show_projects.connect(lambda: self.navigation.setCurrentRow(1))
        self.pages[1].open_workbench.connect(lambda: self.navigation.setCurrentRow(2))

    def _menus(self) -> None:
        file_menu = self.menuBar().addMenu("文件")
        new_action = QAction("新建真实项目", self)
        new_action.setShortcut("Cmd+N")
        new_action.triggered.connect(self.pages[0].create_project)
        file_menu.addAction(new_action)
        backup_action = QAction("创建本地备份", self)
        backup_action.triggered.connect(lambda: self.navigation.setCurrentRow(14))
        file_menu.addAction(backup_action)
        file_menu.addSeparator()
        quit_action = QAction("退出", self)
        quit_action.setShortcut("Cmd+Q")
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)
        project_menu = self.menuBar().addMenu("项目")
        diagnosis_action = QAction("运行项目诊断", self)
        diagnosis_action.triggered.connect(lambda: (self.navigation.setCurrentRow(2), self.pages[2].run_diagnosis()))
        project_menu.addAction(diagnosis_action)
        calculation_action = QAction("打开专业计算", self)
        calculation_action.triggered.connect(lambda: self.navigation.setCurrentRow(7))
        project_menu.addAction(calculation_action)
        help_menu = self.menuBar().addMenu("帮助")
        about = QAction("关于本平台", self)
        about.triggered.connect(self.about)
        help_menu.addAction(about)

    def about(self) -> None:
        QMessageBox.about(
            self, "关于东营油田水保平台",
            f"东营及周边油田水土保持智能专业平台 V{__version__}\n\n"
            "本地单用户专业生产软件。当前版本提供项目、资料、诊断、计算、成果工作稿、规则预审、知识、档案与备份。\n\n"
            "公开示例只用于熟悉流程；正式成果必须经真实原始资料、专业人员及法定程序核验。"
        )

    def navigate(self, row: int) -> None:
        if 0 <= row < len(self.pages):
            self.stack.setCurrentIndex(row)
            self.pages[row].refresh()

    def refresh_current(self) -> None:
        current = self.stack.currentWidget()
        if hasattr(current, "refresh"):
            current.refresh()
        self.project_combo_refresh()

    def project_combo_refresh(self) -> None:
        self.project_combo.blockSignals(True)
        current = self.context.current_project_id
        self.project_combo.clear()
        for project in self.context.projects.list():
            name = project["name"] + ("（公开示例）" if project["is_sample"] else "")
            self.project_combo.addItem(name, project["id"])
        index = self.project_combo.findData(current)
        self.project_combo.setCurrentIndex(max(0, index))
        self.project_combo.blockSignals(False)

    def select_project(self, index: int) -> None:
        project_id = self.project_combo.itemData(index)
        if project_id and project_id != self.context.current_project_id:
            self.context.set_project(project_id)
            self.refresh_current()

    def project_changed(self, _: str) -> None:
        self.project_combo_refresh()

    def closeEvent(self, event) -> None:
        self.context.db.close()
        event.accept()
