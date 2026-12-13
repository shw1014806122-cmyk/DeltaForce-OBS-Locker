from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
    QInputDialog, QLineEdit, QMessageBox, QTabWidget, QTextEdit, QVBoxLayout, QWidget,
)

from app.constants import EXPERTS
from app.ui.dialogs import FormDialog
from app.ui.widgets import Card, Page, Table, button, label


class MultiModelDialog(FormDialog):
    def __init__(self, configs: list[dict], parent=None):
        super().__init__("在线多模型任务分工", parent, 820)
        self.layout.addWidget(label(
            "八个角色可分配不同模型，也可由同一模型分别执行；同一模型承担多个角色不代表多个独立专家。"
            "每个角色单独调用并保存原始意见，仍须人工甄别。",
            "Muted",
        ))
        self.operator = QLineEdit()
        self.operator.setPlaceholderText("填写本次发起在线复核的实际操作人")
        form = QFormLayout()
        form.addRow("复核操作人 *", self.operator)
        self.selectors: dict[str, QComboBox] = {}
        default_id = next(
            (row["id"] for row in configs if row["is_default"] and row["task_type"] in {"AI专家复核", "专家审核", "通用"}),
            "",
        )
        for expert in EXPERTS:
            selector = QComboBox()
            selector.addItem("不调用", "")
            for config in configs:
                selector.addItem(f"{config['name']}｜{config['provider']}｜{config['model']}", config["id"])
            if default_id:
                selector.setCurrentIndex(selector.findData(default_id))
            self.selectors[expert] = selector
            form.addRow(expert, selector)
        self.layout.addLayout(form)
        self.layout.addWidget(self.buttons)
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setText("确认分工")

    def values(self) -> dict:
        operator = self.operator.text().strip()
        assignments = {expert: selector.currentData() for expert, selector in self.selectors.items() if selector.currentData()}
        if not operator:
            raise ValueError("请填写在线复核操作人")
        if not assignments:
            raise ValueError("至少为一个专业分配在线模型")
        return {"operator": operator, "assignments": assignments}


class DispositionDialog(FormDialog):
    def __init__(self, parent=None):
        super().__init__("人工处置在线AI意见", parent, 720)
        self.layout.addWidget(label(
            "采纳或部分采纳会生成一条明确标注为AI来源的待整改线索；驳回和仅记录不会生成整改问题。"
            "任何处置都不是人工专家签字或审核通过。",
            "Muted",
        ))
        form = QFormLayout()
        self.decision = QComboBox()
        self.decision.addItems(["仅记录", "采纳", "部分采纳", "驳回"])
        self.level = QComboBox()
        self.level.addItems(["一级", "二级", "三级", "四级"])
        self.level.setCurrentText("二级")
        self.title = QLineEdit()
        self.title.setPlaceholderText("采纳或部分采纳时必填；概述人工确认后的整改线索")
        self.operator = QLineEdit()
        self.operator.setPlaceholderText("实际处置人")
        form.addRow("处置结论", self.decision)
        form.addRow("整改线索级别", self.level)
        form.addRow("整改线索标题", self.title)
        form.addRow("处置人 *", self.operator)
        self.note = QTextEdit()
        self.note.setPlaceholderText("说明回查的原始资料、计算、采纳或驳回理由及后续处理依据")
        self.note.setMinimumHeight(140)
        form.addRow("处置依据 *", self.note)
        self.layout.addLayout(form)
        self.layout.addWidget(self.buttons)
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setText("记录处置")

    def values(self) -> dict:
        values = {
            "decision": self.decision.currentText(), "level": self.level.currentText(),
            "title": self.title.text().strip(), "operator": self.operator.text().strip(),
            "note": self.note.toPlainText().strip(),
        }
        if not values["operator"] or not values["note"]:
            raise ValueError("处置人和处置依据不能为空")
        if values["decision"] in {"采纳", "部分采纳"} and not values["title"]:
            raise ValueError("采纳或部分采纳时必须填写整改线索标题")
        return values


class ReviewPage(Page):
    def __init__(self, context):
        super().__init__(context, "AI 辅助审核与评审", "八专业离线规则预审 + 经人工确认的在线AI复核；两者都不替代真实专家签字或行政审查。")
        self.banner = Card()
        header = QHBoxLayout()
        self.project_label = label("尚未选择项目", "SectionTitle")
        header.addWidget(self.project_label, 1)
        offline = button("运行八专业离线预审", primary=True)
        offline.clicked.connect(self.run_offline)
        online = button("在线多模型复核…")
        online.clicked.connect(self.run_online)
        header.addWidget(online)
        header.addWidget(offline)
        self.banner.layout.addLayout(header)
        self.summary = label("重大错误未解决时，不具备审核通过条件。", "Muted")
        self.banner.layout.addWidget(self.summary)
        self.layout.addWidget(self.banner)
        tabs = QTabWidget()
        offline_page = QWidget()
        offline_layout = QVBoxLayout(offline_page)
        self.table = Table(["级别", "专家", "问题", "状态", "整改依据"], stretch=2)
        self.table.itemSelectionChanged.connect(self.show_detail)
        offline_layout.addWidget(self.table, 1)
        self.detail = QTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setMaximumHeight(180)
        offline_layout.addWidget(self.detail)
        resolve = button("记录所选问题的整改依据")
        resolve.clicked.connect(self.resolve)
        offline_layout.addWidget(resolve)
        tabs.addTab(offline_page, "离线预审与整改问题")

        ai_card = Card("在线AI独立原始意见与人工处置")
        ai_card.layout.addWidget(label("每个专业角色、模型配置和原始返回单独留痕；AI返回、人工处置和外部专家签署是三类不同记录。", "Muted"))
        self.ai_table = Table(["专业角色", "供应商 / 模型", "调用状态", "人工处置", "处置人", "返回时间"], stretch=1)
        self.ai_table.itemSelectionChanged.connect(self.show_ai_detail)
        ai_card.layout.addWidget(self.ai_table, 1)
        self.ai_detail = QTextEdit()
        self.ai_detail.setReadOnly(True)
        self.ai_detail.setMaximumHeight(210)
        ai_card.layout.addWidget(self.ai_detail)
        dispose = button("人工处置所选AI意见")
        dispose.clicked.connect(self.dispose_online)
        ai_card.layout.addWidget(dispose)
        tabs.addTab(ai_card, "在线AI原始意见与人工处置")
        self.layout.addWidget(tabs, 1)
        self.context.project_changed.connect(lambda _: self.refresh())

    def refresh(self) -> None:
        project = self.context.current_project()
        if not project:
            self.project_label.setText("尚未选择项目")
            self.table.set_rows([])
            self.ai_table.set_rows([])
            self.ai_detail.clear()
            return
        self.project_label.setText(f"{project['code']} · {project['name']}")
        rows = self.context.review.findings(project["id"])
        self.table.set_rows(
            [[row["level"], row["expert"], row["title"], row["status"], row["resolution"]] for row in rows],
            [row["id"] for row in rows],
        )
        opinions = self.context.review.online_opinions(project["id"])
        self.ai_table.set_rows(
            [[
                row["expert"], f"{row['provider']} / {row['model']}", row["status"],
                row["disposition"], row["disposition_by"], row["completed_at"],
            ] for row in opinions],
            [row["id"] for row in opinions],
        )
        summary = self.context.review.summary(project["id"])
        self.summary.setText(f"待整改 {summary['open']} 项 · 其中重大 {summary['major']} 项 · 已记录整改 {summary['resolved']} 项。离线规则和在线AI结果均不构成专业审核通过。")

    def run_offline(self) -> None:
        try:
            project = self.context.require_project()
            self.context.review.run(project["id"])
            self.context.touch()
            self.refresh()
        except Exception as exc:
            self.error(exc)

    def show_detail(self) -> None:
        finding_id = self.table.selected_id()
        if finding_id:
            row = self.context.db.get("review_findings", finding_id)
            self.detail.setPlainText(
                f"{row['expert']} / {row['level']}\n{row['title']}\n\n问题：{row['detail']}\n\n建议：{row['recommendation']}\n\n整改记录：{row['resolution'] or '未记录'}"
            )

    def resolve(self) -> None:
        finding_id = self.table.selected_id()
        if not finding_id:
            return
        resolution, ok = QInputDialog.getMultiLineText(self, "整改与复审依据", "说明修改内容，并列明资料、计算或专业确认依据：")
        if ok:
            try:
                self.context.review.resolve(finding_id, resolution)
                self.context.touch()
                self.refresh()
            except Exception as exc:
                self.error(exc)

    def show_ai_detail(self) -> None:
        opinion_id = self.ai_table.selected_id()
        if not opinion_id:
            return
        row = self.context.db.get("ai_review_opinions", opinion_id)
        run = self.context.db.get("ai_review_runs", row["run_id"])
        self.ai_detail.setPlainText(
            f"{row['expert']}｜{row['provider']} / {row['model']}\n"
            f"任务：{row['task']}\n发起人：{run['requested_by']}｜输入SHA-256：{run['input_sha256']}\n\n"
            f"【原始返回】\n{row['raw_opinion'] or '无'}\n\n【调用错误】\n{row['error'] or '无'}\n\n"
            f"【人工处置】{row['disposition']}｜{row['disposition_by'] or '未处置'}\n"
            f"{row['disposition_note'] or '尚无处置依据'}"
        )

    def dispose_online(self) -> None:
        opinion_id = self.ai_table.selected_id()
        if not opinion_id:
            self.error("请先选择一条在线AI原始意见")
            return
        dialog = DispositionDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            finding_id = self.context.review.dispose_online(opinion_id, **dialog._values)
            self.context.touch()
            self.refresh()
            message = "人工处置已记录，原始AI意见保持不变。"
            if finding_id:
                message += "\n已生成明确标注AI来源的待整改线索，请继续在上方问题清单中跟踪整改。"
            self.info(message)
        except Exception as exc:
            self.error(exc)

    def run_online(self) -> None:
        try:
            project = self.context.require_project()
            configs = self.context.models.list()
            if not configs:
                raise ValueError("请先在“AI 模型管理”中配置兼容接口和密钥")
            dialog = MultiModelDialog(configs, self)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            assignments = dialog._values["assignments"]
            operator = dialog._values["operator"]
            selected_configs = {config_id: self.context.db.get("model_configs", config_id) for config_id in set(assignments.values())}
            assignment_text = "\n".join(
                f"{expert}：{selected_configs[config_id]['provider']} / {selected_configs[config_id]['model']}"
                for expert, config_id in assignments.items()
            )
            endpoints = "\n".join(sorted({config["base_url"] for config in selected_configs.values()}))
            confirmation = QMessageBox(self)
            confirmation.setWindowTitle("在线多模型上传人工确认")
            confirmation.setIcon(QMessageBox.Icon.Warning)
            confirmation.setText(f"确认由{operator}发起{len(assignments)}次独立专业角色调用吗？")
            confirmation.setInformativeText(
                "上传内容：当前项目基本事实、诊断结果和未整改问题（不上传原始文件）\n"
                "数据敏感程度：高（工程与建设单位信息）；未自动脱敏，请确认有权发送\n"
                f"API地址：\n{endpoints}\n任务分工：\n{assignment_text}\n"
                "同一模型承担多个角色不代表多个独立专家；调用完成不等于审核通过。"
            )
            confirmation.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
            confirmation.button(QMessageBox.StandardButton.Yes).setText("确认发送")
            confirmation.button(QMessageBox.StandardButton.Cancel).setText("取消")
            confirmation.setDefaultButton(QMessageBox.StandardButton.Cancel)
            if confirmation.exec() != QMessageBox.StandardButton.Yes:
                return
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                result = self.context.review.run_online(
                    project["id"], assignments, self.context.models, operator,
                )
            finally:
                QApplication.restoreOverrideCursor()
            self.context.touch()
            self.refresh()
            self.info(
                f"在线调用{result['status']}：返回{result['succeeded']}项，失败{result['failed']}项。\n"
                "原始意见已分别保存；请逐条人工甄别，失败项可另行重新发起复核。"
            )
        except Exception as exc:
            self.error(exc)
