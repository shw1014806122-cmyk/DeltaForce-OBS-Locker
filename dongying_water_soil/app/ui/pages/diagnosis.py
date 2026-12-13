from __future__ import annotations

import json

from PySide6.QtWidgets import (
    QDialog, QFileDialog, QHBoxLayout, QInputDialog, QMessageBox, QProgressBar,
    QSplitter, QTabWidget, QTextEdit, QVBoxLayout, QWidget,
)

from app.constants import DOCUMENT_CATEGORIES
from app.ui.dialogs import UnitDialog
from app.ui.widgets import Card, Page, Table, button, label, open_path


class DiagnosisPage(Page):
    def __init__(self, context):
        super().__init__(context, "项目智能诊断", "综合工程事实、资料清单、成果类型和冲突风险；所有法规适用与关键事实均可人工确认。")
        self.banner = Card()
        header = QHBoxLayout()
        self.project_label = label("尚未选择项目", "SectionTitle")
        header.addWidget(self.project_label, 1)
        run = button("运行诊断", primary=True)
        run.clicked.connect(self.run_diagnosis)
        header.addWidget(run)
        self.banner.layout.addLayout(header)
        self.completeness = QProgressBar()
        self.completeness.setRange(0, 100)
        self.banner.layout.addWidget(self.completeness)
        self.summary = label("诊断不会补写缺失事实。", "Muted")
        self.banner.layout.addWidget(self.summary)
        self.layout.addWidget(self.banner)

        self.tabs = QTabWidget()
        self.layout.addWidget(self.tabs, 1)
        result_page = QWidget()
        result_layout = QVBoxLayout(result_page)
        self.result_text = QTextEdit()
        self.result_text.setReadOnly(True)
        result_layout.addWidget(self.result_text)
        self.tabs.addTab(result_page, "诊断报告")
        self._build_documents()
        self._build_units()
        self.context.project_changed.connect(lambda _: self.refresh())

    def _build_documents(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        toolbar = QHBoxLayout()
        for text, handler, primary in (
            ("上传原件", self.import_document, True), ("本地识别", self.recognize, False),
            ("人工确认可用", self.confirm_document, False), ("校验原件", self.verify, False),
            ("打开所在目录", self.open_document, False),
        ):
            widget = button(text, primary=primary)
            widget.clicked.connect(handler)
            toolbar.addWidget(widget)
        toolbar.addStretch()
        layout.addLayout(toolbar)
        self.documents = Table(["文件名称", "资料类别", "状态", "大小", "SHA-256", "识别说明"], stretch=5)
        self.documents.itemSelectionChanged.connect(self.show_document_text)
        layout.addWidget(self.documents, 2)
        self.document_text = QTextEdit()
        self.document_text.setReadOnly(True)
        self.document_text.setPlaceholderText("选择资料查看本地提取内容；原文只读保存，不会因识别而改写。")
        layout.addWidget(self.document_text, 1)
        self.tabs.addTab(page, "资料管理")

    def _build_units(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        toolbar = QHBoxLayout()
        for text, handler, primary, danger in (
            ("新增工程单元", self.add_unit, True, False), ("编辑所选", self.edit_unit, False, False),
            ("移除所选", self.remove_unit, False, True),
        ):
            widget = button(text, primary=primary, danger=danger)
            widget.clicked.connect(handler)
            toolbar.addWidget(widget)
        toolbar.addStretch()
        layout.addLayout(toolbar)
        self.units = Table(["名称", "类型", "阶段", "总占地", "永久", "临时", "扰动", "来源", "确认"], stretch=7)
        layout.addWidget(self.units)
        layout.addWidget(label("面积单位：hm²；土石方单位：m³。不同单元可能空间重叠，需GIS叠加核查，不能仅靠数值判断是否重复。", "Muted"))
        self.tabs.addTab(page, "工程单元")

    def refresh(self) -> None:
        project = self.context.current_project()
        if not project:
            self.project_label.setText("尚未选择项目")
            return
        self.project_label.setText(f"{project['code']} · {project['name']}")
        docs = self.context.documents.list(project["id"])
        self.documents.set_rows(
            [[d["name"], d["category"], d["status"], f"{d['size'] / 1024:.1f} KB", d["sha256"][:12] + "…", d["recognition_note"]] for d in docs],
            [d["id"] for d in docs],
        )
        units = self.context.projects.units(project["id"])
        self.units.set_rows(
            [[u["name"], u["unit_type"], u["data_stage"], u["total_area"], u["permanent_area"], u["temporary_area"], u["disturbed_area"], u["source_note"], "已确认" if u["confirmed"] else "待确认"] for u in units],
            [u["id"] for u in units],
        )
        result = self.context.diagnostics.latest(project["id"])
        self.show_result(result)

    def show_result(self, result: dict | None) -> None:
        if not result:
            self.completeness.setValue(0)
            self.summary.setText("尚未运行诊断。先维护项目事实、上传资料并建立工程单元。")
            self.result_text.setPlainText("")
            return
        self.completeness.setValue(result["completeness"])
        classification = result["classification"]
        self.summary.setText(f"资料完整度 {result['completeness']}% · {classification['type']} · {classification['confidence']}")
        sections = [
            f"【项目基本情况】\n项目ID：{result['project_id']}\n资料：{result['document_count']}份；工程单元：{result['unit_count']}个；计算：{result['calculation_count']}条",
            f"【成果类型辅助判断】\n{classification['type']}\n依据：{classification['basis']}\n确认状态：{classification['confidence']}",
        ]
        if result.get("public_deliverable"):
            sections.append(f"【公开公示成果】\n{result['public_deliverable']}\n这是公开页面披露的历史成果形式，不自动替代当前预判。")
        sections.extend([
            "【待补项目事实】\n" + ("\n".join("· " + item for item in result["missing_facts"]) or "已填写"),
            "【资料清单缺项】\n" + ("\n".join("· " + item for item in result["missing_documents"]) or "清单资料已上传，仍需核验内容"),
            "【专业风险与数据冲突】\n" + ("\n".join("· " + item for item in result["warnings"]) or "当前规则未发现"),
            "【后续工作】\n" + "\n".join(f"{i + 1}. {item}" for i, item in enumerate(result["next_steps"])),
            "【需专业人员确认】\n" + "\n".join("· " + item for item in result["professional_confirmation"]),
            f"【规则来源】\n{result['rule_source']}\n诊断时间：{result['generated_at']}",
        ])
        self.result_text.setPlainText("\n\n".join(sections))

    def run_diagnosis(self) -> None:
        try:
            project = self.context.require_project()
            result = self.context.diagnostics.run(project["id"])
            self.show_result(result)
            self.context.touch()
        except Exception as exc:
            self.error(exc)

    def import_document(self) -> None:
        try:
            project = self.context.require_project()
        except Exception as exc:
            self.error(exc)
            return
        paths, _ = QFileDialog.getOpenFileNames(self, "选择项目原始资料", "", "项目资料 (*.pdf *.docx *.xlsx *.txt *.md *.csv *.json *.geojson *.png *.jpg *.jpeg *.heic *.dxf);;所有文件 (*)")
        if not paths:
            return
        category, ok = QInputDialog.getItem(self, "资料分类", "选择资料类别（分类决定诊断清单）", DOCUMENT_CATEGORIES, 0, False)
        if not ok:
            return
        for path in paths:
            try:
                self.context.documents.import_file(project["id"], path, category)
            except Exception as exc:
                self.error(f"{path}\n{exc}")
        self.context.touch()
        self.refresh()

    def _document_id(self) -> str | None:
        value = self.documents.selected_id()
        if not value:
            self.error("请先选择一份资料")
        return value

    def recognize(self) -> None:
        document_id = self._document_id()
        if document_id:
            try:
                result = self.context.documents.recognize(document_id)
                self.info(f"{result['status']}：{result['note']}")
                self.refresh()
            except Exception as exc:
                self.error(exc)

    def confirm_document(self) -> None:
        document_id = self._document_id()
        if document_id:
            try:
                self.context.documents.confirm(document_id)
                self.context.touch()
                self.refresh()
            except Exception as exc:
                self.error(exc)

    def verify(self) -> None:
        document_id = self._document_id()
        if document_id:
            valid = self.context.documents.verify_original(document_id)
            self.info("原件SHA-256一致，未发现文件内容变化。" if valid else "校验失败：文件缺失或内容已变化，请立即核查档案。")

    def open_document(self) -> None:
        document_id = self._document_id()
        if document_id:
            from pathlib import Path
            document = self.context.db.get("documents", document_id)
            open_path(str(Path(document["stored_path"]).parent))

    def show_document_text(self) -> None:
        document_id = self.documents.selected_id()
        if document_id:
            document = self.context.db.get("documents", document_id)
            self.document_text.setPlainText(document["recognition_text"] or "尚未提取文字。图片、DXF等文件只归档，不会自动编造识别结果。")

    def add_unit(self) -> None:
        try:
            project = self.context.require_project()
        except Exception as exc:
            self.error(exc)
            return
        dialog = UnitDialog(parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                self.context.projects.add_unit(project["id"], dialog._values)
                self.context.touch()
                self.refresh()
            except Exception as exc:
                self.error(exc)

    def edit_unit(self) -> None:
        unit_id = self.units.selected_id()
        if not unit_id:
            return
        project = self.context.require_project()
        unit = self.context.db.get("engineering_units", unit_id)
        dialog = UnitDialog(unit, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                self.context.projects.update_unit(project["id"], unit_id, dialog._values)
                self.context.touch()
                self.refresh()
            except Exception as exc:
                self.error(exc)

    def remove_unit(self) -> None:
        unit_id = self.units.selected_id()
        if not unit_id:
            return
        if QMessageBox.question(self, "确认移除", "移除前会自动保存版本快照。是否继续？") == QMessageBox.StandardButton.Yes:
            try:
                self.context.projects.remove_unit(self.context.current_project_id, unit_id)
                self.context.touch()
                self.refresh()
            except Exception as exc:
                self.error(exc)
