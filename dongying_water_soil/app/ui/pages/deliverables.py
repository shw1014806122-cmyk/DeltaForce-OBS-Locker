from __future__ import annotations

from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QMessageBox, QTextEdit, QVBoxLayout, QWidget

from app.constants import DELIVERABLE_NAMES
from app.ui.dialogs import AcceptanceDialog, MonitoringDialog
from app.ui.widgets import Card, Page, Table, button, label, open_path


class DeliverablePage(Page):
    kind = ""
    purpose = ""
    workflow = ""

    def __init__(self, context, title: str, subtitle: str):
        super().__init__(context, title, subtitle)
        self.project_card = Card()
        self.project_label = label("尚未选择项目", "SectionTitle")
        self.project_card.layout.addWidget(self.project_label)
        self.project_card.layout.addWidget(label(self.purpose, "Muted"))
        self.project_card.layout.addWidget(label("业务流程：" + self.workflow, "Muted"))
        self.layout.addWidget(self.project_card)
        self.add_record_ui()
        quality_card = Card("独立质量门")
        self.quality = Table(["级别", "检查结果"], stretch=1)
        quality_card.layout.addWidget(self.quality)
        actions = QHBoxLayout()
        self.generate_button = button("生成新版本工作稿", primary=True)
        self.generate_button.clicked.connect(self.generate)
        actions.addWidget(self.generate_button)
        actions.addStretch()
        quality_card.layout.addLayout(actions)
        self.layout.addWidget(quality_card)
        history_card = Card("成果版本（不覆盖旧版本）")
        self.history = Table(["版本", "成果名称", "格式", "状态", "生成时间"], stretch=1)
        history_card.layout.addWidget(self.history)
        open_button = button("打开所选成果")
        open_button.clicked.connect(self.open_selected)
        history_card.layout.addWidget(open_button)
        self.layout.addWidget(history_card, 1)
        self.context.project_changed.connect(lambda _: self.refresh())

    def add_record_ui(self) -> None:
        pass

    def refresh(self) -> None:
        project = self.context.current_project()
        enabled = project is not None
        self.generate_button.setEnabled(enabled)
        if not project:
            self.project_label.setText("尚未选择项目")
            self.quality.set_rows([])
            self.history.set_rows([])
            return
        self.project_label.setText(f"{project['code']} · {project['name']}")
        try:
            self.quality.set_rows(self.context.reports.quality_checks(self.kind, project["id"]))
            rows = [row for row in self.context.reports.deliverables(project["id"]) if row["kind"] == self.kind]
            self.history.set_rows(
                [[f"V{row['version']}", row["title"], row["format"], row["status"], row["created_at"]] for row in rows],
                [row["id"] for row in rows],
            )
        except Exception as exc:
            self.error(exc)

    def generate(self) -> None:
        try:
            project = self.context.require_project()
            result = self.context.reports.generate(self.kind, project["id"])
            self.context.touch()
            self.info(f"已生成 {result['title']}\n状态为“工作稿”，请先处理质量门问题并完成专业审核。\n{result['path']}")
            self.refresh()
        except Exception as exc:
            self.error(exc)

    def open_selected(self) -> None:
        record_id = self.history.selected_id()
        if record_id:
            record = self.context.db.get("deliverables", record_id)
            open_path(record["path"])


class PlanBookPage(DeliverablePage):
    kind = "plan_book"
    purpose = "独立方案书中心：工程概况、区域条件、占地、土石方、预测、防治措施、监测、投资、证据链和质量检查。"
    workflow = "资料读取 → 工程分析 → 占地/土石方 → 预测计算 → 防治设计 → 指标与投资 → DOCX工作稿 → 专业审核"

    def __init__(self, context):
        super().__init__(context, "方案书编制", "生成结构化DOCX工作稿；计算只引用独立计算记录，未提供信息保持待补充。")


class PlanTablePage(DeliverablePage):
    kind = "plan_table"
    purpose = "独立方案表中心：先核对报告表适用条件，再组织基本信息、工程单元、计算引用、资料证据与表内核查。"
    workflow = "适用性预判 → 表内数据提取 → 占地与土石方核对 → 防治指标 → XLSX多表工作稿 → 一致性检查"

    def __init__(self, context):
        super().__init__(context, "方案表编制", "输出含方案表、工程单元、计算引用、核查清单和证据清单的XLSX工作稿。")


class MonitoringPage(DeliverablePage):
    kind = "monitoring"
    purpose = "独立监测中心：管理实际监测记录、原始照片、扰动面积、措施实施、问题整改和数据来源。"
    workflow = "方案及批复 → 监测实施 → 真实记录与照片 → 连续性检查 → DOCX监测工作稿 → 专业复核"

    def __init__(self, context):
        super().__init__(context, "监测编制", "严禁编造未开展的监测；没有真实记录时仅生成资料缺口工作稿，不形成监测结论。")

    def add_record_ui(self) -> None:
        card = Card("实际监测记录")
        toolbar = QHBoxLayout()
        add = button("录入实际监测", primary=True)
        add.clicked.connect(self.add_record)
        toolbar.addWidget(add)
        toolbar.addStretch()
        card.layout.addLayout(toolbar)
        self.monitoring = Table(["日期", "位置", "人员", "扰动(hm²)", "现场情况", "证据来源", "确认"], stretch=4)
        card.layout.addWidget(self.monitoring)
        self.layout.addWidget(card, 1)

    def refresh(self) -> None:
        super().refresh()
        if not self.context.current_project_id:
            self.monitoring.set_rows([])
            return
        records = self.context.reports.monitoring_records(self.context.current_project_id)
        self.monitoring.set_rows(
            [[r["monitored_at"], r["location"], r["personnel"], r["disturbed_area"], r["condition_text"], r["source_note"], "已确认" if r["confirmed"] else "待确认"] for r in records]
        )

    def add_record(self) -> None:
        try:
            project = self.context.require_project()
        except Exception as exc:
            self.error(exc)
            return
        dialog = MonitoringDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                values = dialog._values
                if values["photo_path"]:
                    document_id = self.context.documents.import_file(project["id"], values["photo_path"], "现场照片")
                    document = self.context.db.get("documents", document_id)
                    values["photo_path"] = document["stored_path"]
                self.context.reports.add_monitoring(project["id"], values)
                self.context.touch()
                self.refresh()
            except Exception as exc:
                self.error(exc)


class AcceptancePage(DeliverablePage):
    kind = "acceptance"
    purpose = "独立验收中心：比较设计与实际占地、土石方和措施，管理变更、整改、复核及实际完成证据。"
    workflow = "方案批复与设计 → 实际实施证据 → 设计/实际对比 → 整改复核 → DOCX验收工作稿 → 专业人员确认"

    def __init__(self, context):
        super().__init__(context, "验收编制", "不得把未完成措施写成已完成；验收工作稿不等同于验收鉴定、签字或行政程序。")

    def add_record_ui(self) -> None:
        card = Card("措施与实际核查记录")
        toolbar = QHBoxLayout()
        add = button("新增核查记录", primary=True)
        add.clicked.connect(self.add_record)
        toolbar.addWidget(add)
        toolbar.addStretch()
        card.layout.addLayout(toolbar)
        self.acceptance = Table(["核查项", "类别", "设计量", "实际量", "单位", "状态", "实际证据", "问题"], stretch=7)
        card.layout.addWidget(self.acceptance)
        self.layout.addWidget(card, 1)

    def refresh(self) -> None:
        super().refresh()
        if not self.context.current_project_id:
            self.acceptance.set_rows([])
            return
        records = self.context.reports.acceptance_records(self.context.current_project_id)
        self.acceptance.set_rows(
            [[r["measure_name"], r["category"], r["design_quantity"], r["actual_quantity"], r["unit"], r["status"], r["actual_source"], r["issue"]] for r in records]
        )

    def add_record(self) -> None:
        try:
            project = self.context.require_project()
        except Exception as exc:
            self.error(exc)
            return
        dialog = AcceptanceDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                self.context.reports.add_acceptance(project["id"], dialog._values)
                self.context.touch()
                self.refresh()
            except Exception as exc:
                self.error(exc)
