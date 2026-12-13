from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QGridLayout, QHBoxLayout, QLineEdit, QMessageBox, QPushButton, QScrollArea,
    QSpinBox, QTabWidget, QTextEdit, QVBoxLayout, QWidget,
)

from app.constants import (
    DOCUMENT_CATEGORIES, EXPERTS, EXTERNAL_REVIEW_STATEMENT, PROJECT_STATUSES, PROJECT_TYPES,
)
from app.ui.widgets import button, fill_form, label


def optional_float(text: str, title: str, allow_negative: bool = False) -> float | None:
    text = text.strip()
    if not text:
        return None
    try:
        value = float(text)
    except ValueError as exc:
        raise ValueError(f"{title}必须是数字") from exc
    if not allow_negative and value < 0:
        raise ValueError(f"{title}不能为负数")
    return value


class FormDialog(QDialog):
    def __init__(self, title: str, parent=None, width: int = 720):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(width)
        self.layout = QVBoxLayout(self)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setText("保存")
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        self.buttons.accepted.connect(self._save)
        self.buttons.rejected.connect(self.reject)

    def _save(self) -> None:
        try:
            self._values = self.values()
        except ValueError as exc:
            QMessageBox.warning(self, "请检查输入", str(exc))
            return
        self.accept()

    def values(self) -> dict[str, Any]:
        return {}


class ProjectDialog(FormDialog):
    def __init__(self, project: dict[str, Any] | None = None, parent=None):
        self.project = project
        read_only = bool(project and project["is_sample"])
        title = "查看公开资料示例" if read_only else ("编辑项目" if project else "新建真实项目")
        super().__init__(title, parent, 820)
        self.read_only = read_only
        if read_only:
            self.layout.addWidget(label("此项目由公开公示初始化，只能查看或复制为新项目；修改请使用“复制为真实项目”。", "Muted"))
        tabs = QTabWidget()
        self.layout.addWidget(tabs)
        self.fields: dict[str, QLineEdit] = {}

        basic = QWidget()
        grid = QGridLayout(basic)
        definitions = [
            ("name", "项目名称 *", 2), ("client", "建设单位", 1), ("region", "所属区域", 1),
            ("location", "建设地点", 2), ("project_type", "工程类型", 0), ("nature", "建设性质", 0),
            ("scale", "建设规模", 2), ("land_area", "征占地面积（hm²）", 1),
            ("earthwork_volume", "挖填土石方总量（m³）", 1),
            ("longitude", "经度（十进制）", 1), ("latitude", "纬度（十进制）", 1),
        ]
        row = 0
        for key, title, span in definitions:
            if key == "project_type":
                widget = QComboBox()
                widget.addItems(PROJECT_TYPES)
                setattr(self, key, widget)
            elif key == "nature":
                widget = QComboBox()
                widget.addItems(["新建", "改扩建", "改建", "扩建", "维修", "其他"])
                setattr(self, key, widget)
            else:
                widget = QLineEdit()
                self.fields[key] = widget
            container = QWidget()
            box = QVBoxLayout(container)
            box.setContentsMargins(0, 0, 0, 0)
            box.addWidget(label(title, "Muted"))
            box.addWidget(widget)
            if span == 2:
                grid.addWidget(container, row, 0, 1, 2)
                row += 1
            else:
                column = getattr(self, "_half_used", 0)
                grid.addWidget(container, row, column)
                self._half_used = 1 - column
                if self._half_used == 0:
                    row += 1
        tabs.addTab(basic, "基本信息")

        construction = QWidget()
        form = QFormLayout(construction)
        self.content = QTextEdit()
        self.content.setMaximumHeight(130)
        form.addRow("建设内容", self.content)
        self.start_date = QLineEdit()
        self.start_date.setPlaceholderText("YYYY-MM-DD")
        self.end_date = QLineEdit()
        self.end_date.setPlaceholderText("YYYY-MM-DD")
        form.addRow("计划开工", self.start_date)
        form.addRow("计划完工", self.end_date)
        self.notes = QTextEdit()
        self.notes.setMaximumHeight(120)
        form.addRow("项目备注", self.notes)
        tabs.addTab(construction, "建设与工期")

        management = QWidget()
        manage_grid = QGridLayout(management)
        self.contact = QLineEdit()
        self.source = QLineEdit()
        self.manager = QLineEdit()
        self.reviewer = QLineEdit()
        self.status = QComboBox()
        self.status.addItems(PROJECT_STATUSES)
        self.deliverable_type = QLineEdit()
        self.deliverable_type.setPlaceholderText("由诊断辅助判断，最终人工确认")
        self.source_url = QLineEdit()
        self.source_url.setPlaceholderText("公开资料来源URL（如有）")
        fill_form(manage_grid, [
            ("项目联系人", self.contact), ("项目来源", self.source),
            ("项目负责人", self.manager), ("外部审核人员", self.reviewer),
            ("项目状态", self.status), ("成果形式", self.deliverable_type),
            ("公开来源", self.source_url),
        ])
        tabs.addTab(management, "管理信息")
        self.layout.addWidget(self.buttons)
        if project:
            self._load(project)
        if read_only:
            for widget in self.findChildren((QLineEdit, QTextEdit, QComboBox)):
                widget.setEnabled(False)
            self.buttons.button(QDialogButtonBox.StandardButton.Save).setVisible(False)

    def _load(self, project: dict[str, Any]) -> None:
        for key, widget in self.fields.items():
            value = project.get(key)
            widget.setText("" if value is None else str(value))
        self.project_type.setCurrentText(project["project_type"])
        self.nature.setCurrentText(project["nature"])
        for key in ("content", "start_date", "end_date", "contact", "source", "manager", "reviewer", "deliverable_type", "notes", "source_url"):
            widget = getattr(self, key)
            widget.setText(project[key] or "")
            if isinstance(widget, QTextEdit):
                widget.setPlainText(project[key] or "")
        self.status.setCurrentText(project["status"])

    def values(self) -> dict[str, Any]:
        name = self.fields["name"].text().strip()
        if not name:
            raise ValueError("项目名称不能为空")
        start, end = self.start_date.text().strip(), self.end_date.text().strip()
        if start and end and start > end:
            raise ValueError("计划完工时间不能早于计划开工时间")
        values = {key: widget.text().strip() for key, widget in self.fields.items()}
        for key, title in (("land_area", "征占地面积"), ("earthwork_volume", "挖填土石方总量"), ("longitude", "经度"), ("latitude", "纬度")):
            values[key] = optional_float(values[key], title, allow_negative=key in {"longitude", "latitude"})
        if values["longitude"] is not None and not -180 <= values["longitude"] <= 180:
            raise ValueError("经度应位于-180至180之间")
        if values["latitude"] is not None and not -90 <= values["latitude"] <= 90:
            raise ValueError("纬度应位于-90至90之间")
        values.update({
            "project_type": self.project_type.currentText(), "nature": self.nature.currentText(),
            "content": self.content.toPlainText().strip(), "start_date": start, "end_date": end,
            "contact": self.contact.text().strip(), "source": self.source.text().strip(),
            "manager": self.manager.text().strip(), "reviewer": self.reviewer.text().strip(),
            "status": self.status.currentText(), "deliverable_type": self.deliverable_type.text().strip() or "待诊断",
            "notes": self.notes.toPlainText().strip(), "source_url": self.source_url.text().strip(),
        })
        return values


class UnitDialog(FormDialog):
    def __init__(self, unit: dict[str, Any] | None = None, parent=None):
        super().__init__("编辑工程单元" if unit else "新增工程单元", parent, 760)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        self.grid = QGridLayout(body)
        scroll.setWidget(body)
        self.layout.addWidget(scroll)
        self.fields: dict[str, QLineEdit] = {}
        self.name = QLineEdit()
        self.unit_type = QComboBox()
        self.unit_type.addItems(["井场", "站场", "道路", "管线", "集输设施", "临时施工场地", "配套设施", "组合工程", "其他"])
        self.data_stage = QComboBox()
        self.data_stage.addItems(["设计", "实际", "监测", "验收核查"])
        fill_form(self.grid, [("单元名称 *", self.name), ("工程类型", self.unit_type), ("数据阶段", self.data_stage)])
        numeric = [
            ("total_area", "总占地（hm²）"), ("permanent_area", "永久占地（hm²）"),
            ("temporary_area", "临时占地（hm²）"), ("disturbed_area", "扰动面积（hm²）"),
            ("excavation", "挖方（m³）"), ("fill", "填方（m³）"),
            ("borrow", "借方（m³）"), ("discard", "弃方（m³）"),
            ("transfer_in", "调入（m³）"), ("transfer_out", "调出（m³）"),
            ("topsoil_strip", "表土剥离（m³）"), ("topsoil_reuse", "表土回覆（m³）"),
        ]
        for key, title in numeric:
            widget = QLineEdit()
            widget.setPlaceholderText("未知则留空，不得估算冒充实测")
            self.fields[key] = widget
        fill_form(self.grid, [(title, self.fields[key]) for key, title in numeric], start_row=2)
        self.land_type = QLineEdit()
        self.source_note = QLineEdit()
        self.source_note.setPlaceholderText("文件名、图号、测绘成果或公开来源URL *")
        self.confirmed = QCheckBox("已逐项核对原始资料，确认当前单元数据可用")
        extra = QWidget()
        extra_layout = QVBoxLayout(extra)
        extra_layout.setContentsMargins(0, 0, 0, 0)
        extra_layout.addWidget(label("土地类型", "Muted"))
        extra_layout.addWidget(self.land_type)
        extra_layout.addWidget(label("数据来源 *", "Muted"))
        extra_layout.addWidget(self.source_note)
        extra_layout.addWidget(self.confirmed)
        self.grid.addWidget(extra, self.grid.rowCount(), 0, 1, 2)
        self.layout.addWidget(self.buttons)
        if unit:
            self._load(unit)

    def _load(self, unit: dict[str, Any]) -> None:
        self.name.setText(unit["name"])
        self.unit_type.setCurrentText(unit["unit_type"])
        self.data_stage.setCurrentText(unit["data_stage"])
        for key, widget in self.fields.items():
            widget.setText("" if unit[key] is None else str(unit[key]))
        self.land_type.setText(unit["land_type"])
        self.source_note.setText(unit["source_note"])
        self.confirmed.setChecked(bool(unit["confirmed"]))

    def values(self) -> dict[str, Any]:
        if not self.name.text().strip():
            raise ValueError("单元名称不能为空")
        if not self.source_note.text().strip():
            raise ValueError("必须记录数据来源")
        values: dict[str, Any] = {
            "name": self.name.text().strip(), "unit_type": self.unit_type.currentText(),
            "data_stage": self.data_stage.currentText(), "land_type": self.land_type.text().strip(),
            "source_note": self.source_note.text().strip(), "confirmed": int(self.confirmed.isChecked()),
        }
        for key, widget in self.fields.items():
            values[key] = optional_float(widget.text(), key)
        total, permanent, temporary = values["total_area"], values["permanent_area"], values["temporary_area"]
        if total is not None and permanent is not None and temporary is not None and abs(total - permanent - temporary) > 0.0001:
            raise ValueError("总占地与永久、临时占地之和不一致；请保留原资料并先核查")
        return values


class MonitoringDialog(FormDialog):
    def __init__(self, parent=None):
        super().__init__("录入实际监测记录", parent, 760)
        self.layout.addWidget(label("只录入真实开展的监测工作。未拍摄、未测量或未知的内容请留空。", "Muted"))
        grid = QGridLayout()
        self.layout.addLayout(grid)
        self.monitored_at = QLineEdit()
        self.monitored_at.setPlaceholderText("YYYY-MM-DD")
        self.location = QLineEdit()
        self.personnel = QLineEdit()
        self.longitude = QLineEdit()
        self.latitude = QLineEdit()
        self.disturbed_area = QLineEdit()
        self.photo_path = QLineEdit()
        choose = button("选择照片")
        choose.clicked.connect(self._photo)
        photo_widget = QWidget()
        photo_layout = QHBoxLayout(photo_widget)
        photo_layout.setContentsMargins(0, 0, 0, 0)
        photo_layout.addWidget(self.photo_path)
        photo_layout.addWidget(choose)
        fill_form(grid, [
            ("监测日期 *", self.monitored_at), ("监测位置 *", self.location),
            ("监测人员 *", self.personnel), ("扰动面积（hm²）", self.disturbed_area),
            ("经度", self.longitude), ("纬度", self.latitude), ("原始照片", photo_widget),
        ])
        self.condition_text = QTextEdit()
        self.measures_text = QTextEdit()
        self.issues_text = QTextEdit()
        self.rectification_text = QTextEdit()
        self.source_note = QLineEdit()
        self.confirmed = QCheckBox("已与原始记录、照片和现场事实核对")
        for text in (self.condition_text, self.measures_text, self.issues_text, self.rectification_text):
            text.setMaximumHeight(70)
        self.layout.addWidget(label("现场情况 *", "Muted"))
        self.layout.addWidget(self.condition_text)
        self.layout.addWidget(label("措施实施情况", "Muted"))
        self.layout.addWidget(self.measures_text)
        self.layout.addWidget(label("发现问题 / 整改情况", "Muted"))
        self.layout.addWidget(self.issues_text)
        self.layout.addWidget(self.rectification_text)
        self.layout.addWidget(label("记录来源（原始记录表或档案说明）*", "Muted"))
        self.layout.addWidget(self.source_note)
        self.layout.addWidget(self.confirmed)
        self.layout.addWidget(self.buttons)

    def _photo(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择原始现场照片", "", "图片 (*.jpg *.jpeg *.png *.heic);;所有文件 (*)")
        if path:
            self.photo_path.setText(path)

    def values(self) -> dict[str, Any]:
        required = [self.monitored_at, self.location, self.personnel, self.source_note]
        if any(not field.text().strip() for field in required) or not self.condition_text.toPlainText().strip():
            raise ValueError("日期、位置、人员、现场情况和记录来源均为必填")
        return {
            "monitored_at": self.monitored_at.text().strip(), "location": self.location.text().strip(),
            "personnel": self.personnel.text().strip(),
            "longitude": optional_float(self.longitude.text(), "经度", allow_negative=True),
            "latitude": optional_float(self.latitude.text(), "纬度", allow_negative=True),
            "disturbed_area": optional_float(self.disturbed_area.text(), "扰动面积"),
            "photo_path": self.photo_path.text().strip(), "condition_text": self.condition_text.toPlainText().strip(),
            "measures_text": self.measures_text.toPlainText().strip(), "issues_text": self.issues_text.toPlainText().strip(),
            "rectification_text": self.rectification_text.toPlainText().strip(),
            "source_note": self.source_note.text().strip(), "confirmed": int(self.confirmed.isChecked()),
        }


class AcceptanceDialog(FormDialog):
    def __init__(self, parent=None):
        super().__init__("新增验收核查记录", parent, 700)
        self.layout.addWidget(label("设计量与实际量分别记录来源；尚未完成的措施不得写成已完成。", "Muted"))
        grid = QGridLayout()
        self.layout.addLayout(grid)
        self.measure_name = QLineEdit()
        self.category = QComboBox()
        self.category.addItems(["工程措施", "植物措施", "临时措施", "占地变化", "土石方变化", "设计变更", "其他核查"])
        self.design_quantity = QLineEdit()
        self.actual_quantity = QLineEdit()
        self.unit = QLineEdit()
        self.status = QComboBox()
        self.status.addItems(["待核查", "待整改", "已复核"])
        fill_form(grid, [
            ("措施或核查项 *", self.measure_name), ("类别", self.category),
            ("设计数量", self.design_quantity), ("实际完成数量", self.actual_quantity),
            ("计量单位", self.unit), ("核查状态", self.status),
        ])
        self.design_source = QLineEdit()
        self.actual_source = QLineEdit()
        self.issue = QTextEdit()
        self.rectification = QTextEdit()
        for title, widget in (("设计来源（批复、图纸或设计文件）", self.design_source), ("实际来源（施工、监测、现场证据）*", self.actual_source)):
            self.layout.addWidget(label(title, "Muted"))
            self.layout.addWidget(widget)
        self.layout.addWidget(label("问题", "Muted"))
        self.layout.addWidget(self.issue)
        self.layout.addWidget(label("整改及复核记录", "Muted"))
        self.layout.addWidget(self.rectification)
        self.layout.addWidget(self.buttons)

    def values(self) -> dict[str, Any]:
        if not self.measure_name.text().strip() or not self.actual_source.text().strip():
            raise ValueError("措施名称和实际完成来源不能为空")
        design = optional_float(self.design_quantity.text(), "设计数量")
        if design is not None and not self.design_source.text().strip():
            raise ValueError("填写设计数量时必须提供设计来源")
        return {
            "measure_name": self.measure_name.text().strip(), "category": self.category.currentText(),
            "design_quantity": design, "actual_quantity": optional_float(self.actual_quantity.text(), "实际完成数量"),
            "unit": self.unit.text().strip(), "design_source": self.design_source.text().strip(),
            "actual_source": self.actual_source.text().strip(), "status": self.status.currentText(),
            "issue": self.issue.toPlainText().strip(), "rectification": self.rectification.toPlainText().strip(),
        }


class ExternalReviewDialog(FormDialog):
    def __init__(self, deliverable_title: str, parent=None):
        super().__init__("登记外部专业审核", parent, 780)
        self.layout.addWidget(label(f"审核对象：{deliverable_title}", "SectionTitle"))
        self.layout.addWidget(label(
            "仅登记真实发生的外部专业审核。软件不能验证签章法律效力，也不会把AI意见转换成人工专家意见。",
            "Muted",
        ))
        grid = QGridLayout()
        self.layout.addLayout(grid)
        self.reviewer_name = QLineEdit()
        self.organization = QLineEdit()
        self.professional_title = QLineEdit()
        self.expertise = QComboBox()
        self.expertise.addItems(EXPERTS)
        self.reviewed_at = QLineEdit()
        self.reviewed_at.setPlaceholderText("YYYY-MM-DD")
        self.conclusion = QComboBox()
        self.conclusion.addItems(["通过", "整改后复审", "不通过"])
        fill_form(grid, [
            ("审核人员 *", self.reviewer_name), ("所在单位 *", self.organization),
            ("职称或专业身份 *", self.professional_title), ("审核专业", self.expertise),
            ("审核日期 *", self.reviewed_at), ("审核结论", self.conclusion),
        ])
        self.review_scope = QTextEdit("成果全文、计算记录及已归档原始依据")
        self.opinion = QTextEdit()
        self.opinion.setPlaceholderText("如实填写主要审核意见、保留事项及适用范围")
        for title, widget in (("审核范围 *", self.review_scope), ("审核意见 *", self.opinion)):
            widget.setMaximumHeight(80)
            self.layout.addWidget(label(title, "Muted"))
            self.layout.addWidget(widget)
        self.signed_file = QLineEdit()
        self.signed_file.setReadOnly(True)
        self.signed_file.setPlaceholderText("选择包含真实签署意见的文件；归档后计算SHA-256")
        choose = QPushButton("选择签署审核文件")
        choose.clicked.connect(self._choose_file)
        file_row = QHBoxLayout()
        file_row.addWidget(self.signed_file, 1)
        file_row.addWidget(choose)
        self.layout.addWidget(label("签署审核文件 *", "Muted"))
        self.layout.addLayout(file_row)
        self.responsibility = QCheckBox(EXTERNAL_REVIEW_STATEMENT)
        self.layout.addWidget(self.responsibility)
        self.layout.addWidget(self.buttons)

    def _choose_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择外部审核签署文件", "", "文档或图片 (*.pdf *.docx *.jpg *.jpeg *.png);;所有文件 (*)"
        )
        if path:
            self.signed_file.setText(path)

    def values(self) -> dict[str, Any]:
        return {
            "reviewer_name": self.reviewer_name.text().strip(),
            "organization": self.organization.text().strip(),
            "professional_title": self.professional_title.text().strip(),
            "expertise": self.expertise.currentText(),
            "reviewed_at": self.reviewed_at.text().strip(),
            "review_scope": self.review_scope.toPlainText().strip(),
            "conclusion": self.conclusion.currentText(),
            "opinion": self.opinion.toPlainText().strip(),
            "signed_file_path": self.signed_file.text().strip(),
            "responsibility_statement": (
                EXTERNAL_REVIEW_STATEMENT if self.responsibility.isChecked() else ""
            ),
        }
