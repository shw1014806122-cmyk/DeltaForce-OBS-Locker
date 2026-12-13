from __future__ import annotations

import json

from PySide6.QtWidgets import QDialog, QHBoxLayout, QInputDialog, QTextEdit

from app.constants import DELIVERABLE_NAMES
from app.ui.dialogs import AcceptanceDialog, ExternalReviewDialog, MonitoringDialog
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
        external_review = button("登记所选版本的外部审核")
        external_review.clicked.connect(self.add_external_review)
        actions.addWidget(external_review)
        gate = button("执行所选版本的定稿质量门")
        gate.clicked.connect(self.run_quality_gate)
        actions.addWidget(gate)
        actions.addStretch()
        quality_card.layout.addLayout(actions)
        quality_card.layout.addWidget(label(
            "重大或重要问题、未闭环审核意见、非通过外部审核或凭证哈希异常均会阻断；一般事项保留披露。",
            "Muted",
        ))
        self.audit_trail = Table(["记录", "时间", "成果版本", "人员", "结果", "凭证或阻断摘要"], stretch=5)
        quality_card.layout.addWidget(self.audit_trail)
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
            self.audit_trail.set_rows([])
            return
        self.project_label.setText(f"{project['code']} · {project['name']}")
        try:
            self.quality.set_rows(self.context.reports.quality_checks(self.kind, project["id"]))
            rows = [row for row in self.context.reports.deliverables(project["id"]) if row["kind"] == self.kind]
            self.history.set_rows(
                [[f"V{row['version']}", row["title"], row["format"], row["status"], row["created_at"]] for row in rows],
                [row["id"] for row in rows],
            )
            self.refresh_audit(project["id"])
        except Exception as exc:
            self.error(exc)

    def refresh_audit(self, project_id: str) -> None:
        entries = [[
            "外部审核", row["created_at"], f"V{row['deliverable_version']}",
            f"{row['reviewer_name']}｜{row['organization']}", row["conclusion"],
            f"{row['signed_file_name']}｜SHA-256 {row['signed_file_sha256']}",
        ] for row in self.context.reports.external_reviews(project_id)]
        gates = self.context.db.all(
            "SELECT g.*, d.version AS deliverable_version FROM quality_gates g "
            "JOIN deliverables d ON d.id = g.deliverable_id WHERE g.project_id = ?",
            (project_id,),
        )
        for gate in gates:
            checks = json.loads(gate["checks_json"])
            blockers = [text for level, text in checks if level in {"重大", "重要"}]
            entries.append([
                "质量门", gate["created_at"], f"V{gate['deliverable_version']}",
                gate["confirmed_by"], gate["status"], "；".join(blockers) or "无重大或重要阻断项",
            ])
        entries.sort(key=lambda row: row[1], reverse=True)
        self.audit_trail.set_rows(entries)

    def generate(self) -> None:
        try:
            project = self.context.require_project()
            result = self.context.reports.generate(self.kind, project["id"])
            self.context.touch()
            self.info(f"已生成 {result['title']}\n状态为“工作稿”，请先处理质量门问题并完成专业审核。\n{result['path']}")
            self.refresh()
        except Exception as exc:
            self.error(exc)

    def selected_deliverable(self) -> dict:
        record_id = self.history.selected_id()
        if not record_id:
            raise ValueError("请先在成果版本列表中选择一个具体版本")
        record = self.context.db.get("deliverables", record_id)
        if not record or record["kind"] != self.kind:
            raise ValueError("所选成果版本不属于当前编制中心")
        return record

    def add_external_review(self) -> None:
        try:
            deliverable = self.selected_deliverable()
        except Exception as exc:
            self.error(exc)
            return
        dialog = ExternalReviewDialog(deliverable["title"], self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            values = dialog._values
            signed_file_path = values.pop("signed_file_path")
            document_id = self.context.documents.import_file(
                deliverable["project_id"], signed_file_path, "外部专业审核"
            )
            self.context.reports.add_external_review(
                deliverable["project_id"],
                {**values, "deliverable_id": deliverable["id"], "document_id": document_id},
            )
            self.context.touch()
            self.refresh()
            self.info("外部专业审核及签署文件哈希已登记；审核结论仍须通过定稿质量门核验。")
        except Exception as exc:
            self.error(exc)

    def run_quality_gate(self) -> None:
        try:
            deliverable = self.selected_deliverable()
            reviews = [
                row for row in self.context.reports.external_reviews(
                    deliverable["project_id"], deliverable["id"]
                ) if row["conclusion"] == "通过"
            ]
            if not reviews:
                raise ValueError("当前成果版本没有结论为“通过”的外部专业审核记录")
            names = [
                f"{row['reviewed_at']}｜{row['reviewer_name']}｜{row['organization']}｜{row['expertise']}"
                for row in reviews
            ]
            selected, ok = QInputDialog.getItem(
                self, "选择外部审核记录", "本次质量门使用的已签署审核记录：", names, 0, False
            )
            if not ok:
                return
            confirmed_by, ok = QInputDialog.getText(
                self, "质量门操作确认", "操作人姓名（不得代替外部审核人员签署）："
            )
            if not ok:
                return
            gate = self.context.reports.apply_quality_gate(
                deliverable["id"], reviews[names.index(selected)]["id"], confirmed_by
            )
            self.context.touch()
            self.refresh()
            self.info(
                "质量门通过，成果状态已更新为“质量门通过·待签章”。\n"
                "仍须完成依法要求的签字签章和行政/验收程序，不代表行政许可或验收通过。"
            )
        except Exception as exc:
            self.refresh()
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
        summarize = button("汇总已确认监测记录")
        summarize.clicked.connect(self.summarize)
        toolbar.addWidget(summarize)
        toolbar.addStretch()
        card.layout.addLayout(toolbar)
        self.monitoring = Table(["日期", "位置", "人员", "扰动(hm²)", "现场情况", "证据来源", "确认"], stretch=4)
        card.layout.addWidget(self.monitoring)
        self.summary_output = QTextEdit()
        self.summary_output.setReadOnly(True)
        self.summary_output.setMaximumHeight(150)
        self.summary_output.setPlaceholderText("汇总仅纳入已确认记录；结果保存后仍须在专业计算页完成人工确认。")
        card.layout.addWidget(self.summary_output)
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

    def summarize(self) -> None:
        try:
            project = self.context.require_project()
            source, accepted = QInputDialog.getMultiLineText(
                self, "监测汇总依据", "汇总核查记录或资料来源（必填）"
            )
            if not accepted:
                return
            record = self.context.calculations.monitoring_summary(project["id"], source.strip())
            self.summary_output.setPlainText(
                f"独立复核：{record['status']}；人工状态：{record['review_status']}\n"
                + json.dumps(json.loads(record["result_json"]), ensure_ascii=False, indent=2)
            )
            self.context.touch()
        except Exception as exc:
            self.error(exc)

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
        summarize = button("核算已复核措施数量")
        summarize.clicked.connect(self.summarize)
        toolbar.addWidget(summarize)
        toolbar.addStretch()
        card.layout.addLayout(toolbar)
        self.acceptance = Table(["核查项", "类别", "设计量", "实际量", "单位", "状态", "实际证据", "问题"], stretch=7)
        card.layout.addWidget(self.acceptance)
        self.summary_output = QTextEdit()
        self.summary_output.setReadOnly(True)
        self.summary_output.setMaximumHeight(150)
        self.summary_output.setPlaceholderText("按类别和单位汇总已复核记录，不跨单位合计，不自动生成验收通过结论。")
        card.layout.addWidget(self.summary_output)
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

    def summarize(self) -> None:
        try:
            project = self.context.require_project()
            source, accepted = QInputDialog.getMultiLineText(
                self, "验收数量核算依据", "本次核算记录或资料来源（必填）"
            )
            if not accepted:
                return
            record = self.context.calculations.acceptance_summary(project["id"], source.strip())
            self.summary_output.setPlainText(
                f"独立复核：{record['status']}；人工状态：{record['review_status']}\n"
                + json.dumps(json.loads(record["result_json"]), ensure_ascii=False, indent=2)
            )
            self.context.touch()
        except Exception as exc:
            self.error(exc)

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
