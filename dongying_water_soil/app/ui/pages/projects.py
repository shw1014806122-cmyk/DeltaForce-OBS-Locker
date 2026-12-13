from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel,
    QLineEdit, QMessageBox, QProgressBar, QPushButton, QScrollArea, QSplitter,
    QTabWidget, QTextEdit, QVBoxLayout, QWidget,
)

from app.constants import PROJECT_STATUSES
from app.database import utc_now
from app.ui.dialogs import ProjectDialog, UnitDialog
from app.ui.widgets import Card, Page, StatCard, Table, button, hbox, label, open_path


class DashboardPage(Page):
    show_projects = Signal()

    def __init__(self, context):
        super().__init__(context, "项目智能驾驶舱", "真实项目进度、资料缺项与质量风险集中在这里。公开示例不计入生产经营统计。")
        actions = QHBoxLayout()
        self.new_button = button("新建真实项目", primary=True)
        self.new_button.clicked.connect(self.create_project)
        self.project_button = button("进入项目工作台")
        self.project_button.clicked.connect(self.show_projects)
        actions.addStretch()
        actions.addWidget(self.project_button)
        actions.addWidget(self.new_button)
        self.layout.addLayout(actions)
        stats = QGridLayout()
        stats.setSpacing(12)
        self.cards = [
            StatCard("真实项目", "0", "不含公开资料示例"),
            StatCard("正在推进", "0", "资料、诊断、编制与整改"),
            StatCard("待审核确认", "0", "AI预审与专业人员确认"),
            StatCard("已交付归档", "0", "交付、归档及结算项目"),
        ]
        for index, card in enumerate(self.cards):
            stats.addWidget(card, 0, index)
        self.layout.addLayout(stats)
        split = QSplitter()
        task_card = Card("优先待办")
        self.tasks = Table(["优先级", "待办事项", "所属项目", "操作提示"], stretch=2)
        task_card.layout.addWidget(self.tasks)
        complete = button("标记所选待办已完成")
        complete.clicked.connect(self.complete_task)
        task_card.layout.addWidget(complete)
        split.addWidget(task_card)
        recent_card = Card("近期项目")
        self.recent = Table(["项目编号", "项目名称", "类型", "状态"], stretch=1)
        self.recent.doubleClicked.connect(self.open_selected)
        recent_card.layout.addWidget(self.recent)
        split.addWidget(recent_card)
        split.setSizes([720, 560])
        self.layout.addWidget(split, 1)
        notice = label("安全边界：项目资料默认仅保存在本机；在线模型调用需逐次确认。离线规则预审不等于真实专家审核。", "Muted")
        self.layout.addWidget(notice)
        self._task_ids: list[str] = []

    def refresh(self) -> None:
        data = self.context.projects.dashboard()
        for card, key in zip(self.cards, ("total", "active", "review", "delivered")):
            card.set_value(data[key])
        self._task_ids = [row["id"] for row in data["tasks"]]
        self.tasks.set_rows(
            [[row["priority"], row["title"], row["project_name"] or "全局", row["detail"]] for row in data["tasks"]],
            self._task_ids,
        )
        self.recent.set_rows(
            [[row["code"], row["name"] + ("（公开示例）" if row["is_sample"] else ""), row["project_type"], row["status"]] for row in data["recent"]],
            [row["id"] for row in data["recent"]],
        )

    def create_project(self) -> None:
        dialog = ProjectDialog(parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                project_id = self.context.projects.create(dialog._values)
                self.context.set_project(project_id)
                self.context.touch()
                self.info("真实项目已创建。下一步请上传原始资料并运行诊断。")
                self.show_projects.emit()
            except Exception as exc:
                self.error(exc)

    def complete_task(self) -> None:
        task_id = self.tasks.selected_id()
        if not task_id:
            return
        self.context.projects.complete_task(task_id)
        self.context.touch()
        self.refresh()

    def open_selected(self) -> None:
        project_id = self.recent.selected_id()
        if project_id:
            self.context.set_project(project_id)
            self.show_projects.emit()


class ProjectsPage(Page):
    open_workbench = Signal()

    def __init__(self, context):
        super().__init__(context, "项目管理", "创建独立项目档案、维护项目事实并控制状态流转；原始公开示例只读。")
        toolbar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索项目编号、名称或建设单位")
        self.search.textChanged.connect(self.refresh)
        toolbar.addWidget(self.search, 1)
        for text, handler, primary in (
            ("新建项目", self.create, True), ("编辑项目", self.edit, False),
            ("复制为真实项目", self.copy_sample, False), ("设为当前项目", self.activate, False),
            ("状态流转", self.change_status, False),
        ):
            widget = button(text, primary=primary)
            widget.clicked.connect(handler)
            toolbar.addWidget(widget)
        self.layout.addLayout(toolbar)
        self.table = Table(["项目编号", "项目名称", "建设单位", "区域", "工程类型", "占地(hm²)", "状态", "版本"], stretch=1)
        self.table.doubleClicked.connect(self.activate)
        self.table.itemSelectionChanged.connect(self.show_detail)
        self.layout.addWidget(self.table, 1)
        self.detail = label("选择项目查看数据来源与责任提示。", "Muted")
        self.detail.setMinimumHeight(60)
        self.layout.addWidget(self.detail)

    def refresh(self) -> None:
        projects = self.context.projects.list(self.search.text())
        self.table.set_rows(
            [[p["code"], p["name"] + ("  [公开示例]" if p["is_sample"] else ""), p["client"], p["region"], p["project_type"], p["land_area"], p["status"], p["version"]] for p in projects],
            [p["id"] for p in projects],
        )
        if self.context.current_project_id:
            for index, project_id in enumerate(self.table._ids):
                if project_id == self.context.current_project_id:
                    self.table.selectRow(index)
                    break
        self.show_detail()

    def selected(self) -> dict | None:
        project_id = self.table.selected_id()
        return self.context.db.get("projects", project_id) if project_id else None

    def show_detail(self) -> None:
        project = self.selected()
        if not project:
            self.detail.setText("选择项目查看数据来源与责任提示。")
            return
        source = project["source_url"] or project["source"] or "未记录来源"
        self.detail.setText(f"建设内容：{project['content'] or '未提供'}\n来源：{source}\n说明：{project['notes'] or '无补充说明'}")

    def create(self) -> None:
        dialog = ProjectDialog(parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                project_id = self.context.projects.create(dialog._values)
                self.context.set_project(project_id)
                self.context.touch()
                self.refresh()
            except Exception as exc:
                self.error(exc)

    def edit(self) -> None:
        project = self.selected()
        if not project:
            return
        dialog = ProjectDialog(project, self)
        if dialog.exec() == QDialog.DialogCode.Accepted and not project["is_sample"]:
            try:
                self.context.projects.update(project["id"], dialog._values)
                self.context.touch()
                self.refresh()
            except Exception as exc:
                self.error(exc)

    def copy_sample(self) -> None:
        project = self.selected()
        if not project:
            return
        data = {key: project[key] for key in (
            "name", "client", "location", "region", "longitude", "latitude", "project_type", "nature",
            "scale", "content", "land_area", "earthwork_volume", "source_url",
        ) if key in project}
        data["name"] = project["name"].replace("（公开资料示例）", "") + "（真实资料待核）"
        data["notes"] = "复制自公开资料示例，所有事实均须用合法原始资料重新确认。"
        data["deliverable_type"] = "待诊断"
        dialog = ProjectDialog(parent=self)
        dialog.setWindowTitle("复制公开示例为真实项目")
        dialog._load({**project, **data, "is_sample": 0})
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                project_id = self.context.projects.create(dialog._values)
                self.context.set_project(project_id)
                self.context.touch()
                self.refresh()
            except Exception as exc:
                self.error(exc)

    def activate(self) -> None:
        project_id = self.table.selected_id()
        if project_id:
            self.context.set_project(project_id)
            self.open_workbench.emit()

    def change_status(self) -> None:
        project = self.selected()
        if not project:
            return
        if project["is_sample"]:
            self.error("公开示例不参与真实项目状态流转")
            return
        status, ok = QInputDialog.getItem(self, "项目状态流转", "选择下一状态", PROJECT_STATUSES, PROJECT_STATUSES.index(project["status"]), False)
        if ok:
            try:
                self.context.projects.set_status(project["id"], status)
                self.context.touch()
                self.refresh()
            except Exception as exc:
                self.error(exc)
