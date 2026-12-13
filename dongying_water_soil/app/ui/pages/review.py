from __future__ import annotations

import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QHBoxLayout, QInputDialog, QMessageBox, QTextEdit

from app.database import utc_now
from app.ui.widgets import Card, Page, Table, button, label


class ReviewPage(Page):
    def __init__(self, context):
        super().__init__(context, "AI 专家审核与评审", "八专业离线规则预审 + 经人工确认的在线AI复核；两者都不替代真实专家签字或行政审查。")
        self.banner = Card()
        header = QHBoxLayout()
        self.project_label = label("尚未选择项目", "SectionTitle")
        header.addWidget(self.project_label, 1)
        offline = button("运行八专业离线预审", primary=True)
        offline.clicked.connect(self.run_offline)
        online = button("在线 AI 复核…")
        online.clicked.connect(self.run_online)
        header.addWidget(online)
        header.addWidget(offline)
        self.banner.layout.addLayout(header)
        self.summary = label("重大错误未解决时，不具备审核通过条件。", "Muted")
        self.banner.layout.addWidget(self.summary)
        self.layout.addWidget(self.banner)
        self.table = Table(["级别", "专家", "问题", "状态", "整改依据"], stretch=2)
        self.table.itemSelectionChanged.connect(self.show_detail)
        self.layout.addWidget(self.table, 1)
        self.detail = QTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setMaximumHeight(180)
        self.layout.addWidget(self.detail)
        resolve = button("记录所选问题的整改依据")
        resolve.clicked.connect(self.resolve)
        self.layout.addWidget(resolve)
        self.context.project_changed.connect(lambda _: self.refresh())

    def refresh(self) -> None:
        project = self.context.current_project()
        if not project:
            self.project_label.setText("尚未选择项目")
            self.table.set_rows([])
            return
        self.project_label.setText(f"{project['code']} · {project['name']}")
        rows = self.context.review.findings(project["id"])
        self.table.set_rows(
            [[row["level"], row["expert"], row["title"], row["status"], row["resolution"]] for row in rows],
            [row["id"] for row in rows],
        )
        summary = self.context.review.summary(project["id"])
        self.summary.setText(f"待整改 {summary['open']} 项 · 其中重大 {summary['major']} 项 · 已记录整改 {summary['resolved']} 项。离线规则结果不构成专业审核通过。")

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

    def run_online(self) -> None:
        try:
            project = self.context.require_project()
            configs = self.context.models.list()
            if not configs:
                raise ValueError("请先在“AI 模型管理”中配置兼容接口和密钥")
            names = [f"{c['name']}｜{c['provider']}｜{c['model']}" for c in configs]
            selected, ok = QInputDialog.getItem(self, "选择在线模型", "本次仅使用一个模型作复核，不伪装成八个独立在线专家", names, 0, False)
            if not ok:
                return
            config = configs[names.index(selected)]
            diagnosis = self.context.diagnostics.run(project["id"], save=False)
            open_findings = self.context.review.findings(project["id"], include_resolved=False)
            payload = {
                "project": {key: project[key] for key in ("code", "name", "client", "location", "project_type", "content", "land_area", "earthwork_volume")},
                "diagnosis": diagnosis,
                "open_rule_findings": [{key: row[key] for key in ("expert", "level", "title", "detail")} for row in open_findings],
            }
            confirmation = QMessageBox(self)
            confirmation.setWindowTitle("在线上传人工确认")
            confirmation.setIcon(QMessageBox.Icon.Warning)
            confirmation.setText("确认后才会向在线模型发送数据。是否继续？")
            confirmation.setInformativeText(
                f"上传内容：当前项目基本事实、诊断结果和未整改问题（不上传原始文件）\n"
                f"数据敏感程度：高（工程与建设单位信息）\nAI供应商：{config['provider']}\n模型：{config['model']}\n"
                f"API地址：{config['base_url']}\n脱敏：未自动脱敏，请确认有权发送\n目的：辅助复核专业缺项与一致性问题"
            )
            confirmation.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
            confirmation.button(QMessageBox.StandardButton.Yes).setText("确认发送")
            confirmation.button(QMessageBox.StandardButton.Cancel).setText("取消")
            if confirmation.exec() != QMessageBox.StandardButton.Yes:
                return
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                content = self.context.models.chat(config["id"], [
                    {"role": "system", "content": "你是水土保持复核助手。只能基于输入发现缺项和矛盾，不得补造工程事实、监测数据、坐标、尺寸、参数或法规条文。输出中文问题清单，并明确需人工确认事项。"},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
                ])
            finally:
                QApplication.restoreOverrideCursor()
            self.context.db.insert("review_findings", {
                "project_id": project["id"], "deliverable_type": "综合成果", "expert": "总审核专家",
                "level": "四级", "title": f"在线AI复核意见（{config['provider']}，待人工甄别）",
                "detail": content, "recommendation": "逐条回查原始资料；采纳或驳回均须记录依据，不得直接自动整改。",
                "created_at": utc_now(),
            })
            self.context.touch()
            self.refresh()
        except Exception as exc:
            self.error(exc)
