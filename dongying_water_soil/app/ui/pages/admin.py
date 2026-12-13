from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
    QFormLayout, QGridLayout, QHBoxLayout, QLineEdit, QMessageBox, QSpinBox,
    QSplitter, QTextEdit, QVBoxLayout,
)

from app import APP_NAME
from app.services.models import PROVIDERS
from app.ui.dialogs import FormDialog
from app.ui.widgets import (
    Card, Page, StatCard, Table, button, fill_form, label, open_path,
)


class KnowledgeDialog(FormDialog):
    def __init__(self, parent=None):
        super().__init__("新增法规与区域知识", parent, 760)
        self.layout.addWidget(label("仅录入已经核验的法规、标准或区域资料；未知信息请留空，不得以示例内容代替真实来源。", "Muted"))
        self.fields: dict[str, QLineEdit] = {}
        form = QFormLayout()
        definitions = [
            ("category", "类别", "如：国家法规、技术标准、区域自然条件"),
            ("title", "标题 *", "法规、标准或资料的正式名称"),
            ("number", "文号 / 标准号", "未知则留空"),
            ("issuer", "发布机构", "未知则留空"),
            ("publish_date", "发布日期", "YYYY-MM-DD，未知则留空"),
            ("effective_date", "生效日期", "YYYY-MM-DD，未知则留空"),
            ("status", "效力状态", "须依据正式来源填写"),
            ("region", "适用区域", "须依据正式来源填写"),
            ("source_url", "来源地址 *", "公开来源 URL 或本机来源文件路径"),
        ]
        for key, title, placeholder in definitions:
            field = QLineEdit()
            field.setPlaceholderText(placeholder)
            self.fields[key] = field
            form.addRow(title, field)
        self.content = QTextEdit()
        self.content.setPlaceholderText("录入经核验的正文或摘要，并保留适用边界；不得补造条文、参数或区域事实。")
        self.content.setMinimumHeight(180)
        form.addRow("内容 *", self.content)
        self.layout.addLayout(form)
        self.layout.addWidget(self.buttons)

    def values(self) -> dict[str, Any]:
        values = {key: field.text().strip() for key, field in self.fields.items()}
        values["content"] = self.content.toPlainText().strip()
        if not values["title"] or not values["content"] or not values["source_url"]:
            raise ValueError("标题、内容和来源地址均为必填")
        return values


class KnowledgePage(Page):
    def __init__(self, context):
        super().__init__(context, "法规与区域知识库", "支持空格分隔多关键词及类别、效力状态、适用区域组合检索；摘要只用于辅助核查，适用性仍须依据正式原文人工确认。")
        toolbar = QHBoxLayout()
        self.keyword = QLineEdit()
        self.keyword.setPlaceholderText("搜索标题、内容、文号、发布机构或区域")
        self.keyword.textChanged.connect(self.refresh)
        toolbar.addWidget(self.keyword, 1)
        self.category_filter = QComboBox()
        self.category_filter.currentTextChanged.connect(self.refresh)
        toolbar.addWidget(self.category_filter)
        self.status_filter = QComboBox()
        self.status_filter.currentTextChanged.connect(self.refresh)
        toolbar.addWidget(self.status_filter)
        self.region_filter = QComboBox()
        self.region_filter.currentTextChanged.connect(self.refresh)
        toolbar.addWidget(self.region_filter)
        add = button("新增知识条目", primary=True)
        add.clicked.connect(self.add_entry)
        toolbar.addWidget(add)
        self.layout.addLayout(toolbar)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        table_card = Card("知识条目")
        self.table = Table(["类别", "标题", "文号 / 标准号", "状态", "适用区域"], stretch=1)
        self.table.itemSelectionChanged.connect(self.show_detail)
        self.table.doubleClicked.connect(self.show_detail)
        table_card.layout.addWidget(self.table)
        splitter.addWidget(table_card)
        detail_card = Card("条目详情与来源")
        self.detail = QTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setPlaceholderText("选择知识条目查看完整内容、效力状态和来源。")
        detail_card.layout.addWidget(self.detail)
        self.source_button = button("打开来源")
        self.source_button.clicked.connect(self.open_source)
        self.source_button.setEnabled(False)
        detail_card.layout.addWidget(self.source_button)
        splitter.addWidget(detail_card)
        splitter.setSizes([850, 430])
        self.layout.addWidget(splitter, 1)
        self._entries: dict[str, dict[str, Any]] = {}

    def refresh(self) -> None:
        entries = self.context.knowledge.list()
        filter_definitions = (
            (self.category_filter, "全部类别", "category"),
            (self.status_filter, "全部效力状态", "status"),
            (self.region_filter, "全部适用区域", "region"),
        )
        selected: dict[str, str] = {}
        for combo, all_label, key in filter_definitions:
            previous = combo.currentText()
            values = sorted({str(row.get(key) or "") for row in entries if row.get(key)})
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(all_label)
            combo.addItems(values)
            combo.setCurrentText(previous if previous in values else all_label)
            combo.blockSignals(False)
            selected[key] = "" if combo.currentText() == all_label else combo.currentText()

        filtered = self.context.knowledge.search(
            keyword=self.keyword.text(), category=selected["category"],
            status=selected["status"], region=selected["region"],
        )
        self._entries = {row["id"]: row for row in filtered}
        self.table.set_rows(
            [[row["category"], row["title"], row["number"], row["status"], row["region"]] for row in filtered],
            [row["id"] for row in filtered],
        )
        self.show_detail()

    def selected_entry(self) -> dict[str, Any] | None:
        entry_id = self.table.selected_id()
        return self._entries.get(entry_id) if entry_id else None

    def show_detail(self) -> None:
        entry = self.selected_entry()
        if not entry:
            self.detail.clear()
            self.source_button.setEnabled(False)
            return
        metadata = (
            f"类别：{entry['category'] or '未填写'}\n"
            f"标题：{entry['title']}\n"
            f"文号 / 标准号：{entry['number'] or '未填写'}\n"
            f"发布机构：{entry['issuer'] or '未填写'}\n"
            f"发布日期：{entry['publish_date'] or '未填写'}\n"
            f"生效日期：{entry['effective_date'] or '未填写'}\n"
            f"效力状态：{entry['status'] or '未填写'}\n"
            f"适用区域：{entry['region'] or '未填写'}\n"
            f"来源：{entry['source_url']}\n"
            f"核验时间：{entry['verified_at'] or '未记录'}"
        )
        self.detail.setPlainText(f"{metadata}\n\n【内容】\n{entry['content']}")
        self.source_button.setEnabled(bool(entry["source_url"]))

    def open_source(self) -> None:
        entry = self.selected_entry()
        if not entry or not entry["source_url"]:
            self.error("请先选择具有来源地址的知识条目")
            return
        source = entry["source_url"].strip()
        try:
            if source.startswith(("http://", "https://")):
                if not QDesktopServices.openUrl(QUrl(source)):
                    raise RuntimeError("系统未能打开该来源地址")
            else:
                path = Path(source).expanduser()
                if not path.exists():
                    raise ValueError("来源文件不存在，请核查原始路径")
                open_path(str(path))
        except Exception as exc:
            self.error(exc)

    def add_entry(self) -> None:
        dialog = KnowledgeDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self.context.knowledge.add(dialog._values)
            self.context.touch()
            self.refresh()
            self.info("知识条目已保存。后续引用时仍须核对正式原文及适用条件。")
        except Exception as exc:
            self.error(exc)


class ModelDialog(FormDialog):
    def __init__(self, config: dict[str, Any] | None = None, parent=None):
        super().__init__("编辑模型配置" if config else "新增模型配置", parent, 680)
        self.layout.addWidget(label("仅配置兼容接口。远程接口必须使用HTTPS，HTTP仅限本机回环地址；API密钥加密保存在本机且不会回显，在线发送项目资料必须另行人工确认。", "Muted"))
        form = QFormLayout()
        self.name = QLineEdit()
        self.provider = QComboBox()
        self.provider.setEditable(True)
        self.provider.addItems(list(PROVIDERS))
        self.model = QLineEdit()
        self.task_type = QComboBox()
        self.task_type.setEditable(True)
        self.task_type.addItems(["项目诊断", "AI专家复核", "通用"])
        self.base_url = QLineEdit()
        self.base_url.setPlaceholderText("https://服务地址/v1")
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key.setPlaceholderText("编辑时留空表示保留原密钥；列表和详情均不显示密钥")
        self.timeout = QSpinBox()
        self.timeout.setRange(5, 600)
        self.timeout.setValue(60)
        self.timeout.setSuffix(" 秒")
        self.is_default = QCheckBox("设为该任务的默认配置")
        form.addRow("配置名称 *", self.name)
        form.addRow("供应商 *", self.provider)
        form.addRow("模型名称 *", self.model)
        form.addRow("任务类型", self.task_type)
        form.addRow("API 地址 *", self.base_url)
        form.addRow("API 密钥", self.api_key)
        form.addRow("连接超时", self.timeout)
        form.addRow("默认配置", self.is_default)
        self.layout.addLayout(form)
        self.layout.addWidget(self.buttons)
        if config:
            self.name.setText(config["name"])
            self.provider.setCurrentText(config["provider"])
            self.model.setText(config["model"])
            self.task_type.setCurrentText(config["task_type"])
            self.base_url.setText(config["base_url"])
            self.timeout.setValue(int(config["timeout"]))
            self.is_default.setChecked(bool(config["is_default"]))

    def values(self) -> dict[str, Any]:
        values = {
            "name": self.name.text().strip(),
            "provider": self.provider.currentText().strip(),
            "model": self.model.text().strip(),
            "task_type": self.task_type.currentText().strip() or "项目诊断",
            "base_url": self.base_url.text().strip(),
            "api_key": self.api_key.text(),
            "timeout": self.timeout.value(),
            "is_default": self.is_default.isChecked(),
        }
        if not all(values[key] for key in ("name", "provider", "model", "base_url")):
            raise ValueError("配置名称、供应商、API地址和模型名称均为必填")
        return values


class ModelsPage(Page):
    def __init__(self, context):
        super().__init__(context, "AI 模型管理", "管理兼容接口及本机密钥状态；测试连接不会发送项目资料，正式在线调用须逐次人工确认。")
        toolbar = QHBoxLayout()
        for text, handler, primary in (
            ("新增配置", self.add_config, True),
            ("编辑所选", self.edit_config, False),
            ("测试连接", self.test_connection, False),
        ):
            widget = button(text, primary=primary)
            widget.clicked.connect(handler)
            toolbar.addWidget(widget)
        toolbar.addStretch()
        self.layout.addLayout(toolbar)
        self.table = Table(["配置名称", "供应商", "模型", "任务", "API 地址", "密钥状态", "默认"], stretch=4)
        self.table.doubleClicked.connect(self.edit_config)
        self.layout.addWidget(self.table, 1)
        self.layout.addWidget(label("安全说明：表格仅显示“已配置 / 未配置”，绝不显示密钥。测试只请求 GET /models，不发送项目基本事实、原始资料、成果或经营数据。", "Muted"))

    def refresh(self) -> None:
        configs = self.context.models.list()
        self.table.set_rows(
            [[row["name"], row["provider"], row["model"], row["task_type"], row["base_url"], "已配置" if row["has_key"] else "未配置", "是" if row["is_default"] else "否"] for row in configs],
            [row["id"] for row in configs],
        )

    def add_config(self) -> None:
        dialog = ModelDialog(parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self.context.models.save(dialog._values)
            self.context.touch()
            self.refresh()
            self.info("模型配置已保存，API 密钥未在界面或日志中显示。")
        except Exception as exc:
            self.error(exc)

    def edit_config(self) -> None:
        config_id = self.table.selected_id()
        if not config_id:
            self.error("请先选择一个模型配置")
            return
        config = self.context.db.get("model_configs", config_id)
        if not config:
            self.error("模型配置不存在")
            return
        dialog = ModelDialog(config, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self.context.models.save(dialog._values, config_id)
            self.context.touch()
            self.refresh()
            self.info("模型配置已更新；未填写新密钥时已保留原密钥。")
        except Exception as exc:
            self.error(exc)

    def test_connection(self) -> None:
        config_id = self.table.selected_id()
        if not config_id:
            self.error("请先选择要测试的模型配置")
            return
        confirmation = QMessageBox(self)
        confirmation.setWindowTitle("确认测试模型连接")
        confirmation.setIcon(QMessageBox.Icon.Information)
        confirmation.setText("是否向所选接口发起连接测试？")
        confirmation.setInformativeText("本次仅请求 GET /models 以检查接口连通性，可能携带该配置的 API 密钥用于身份认证；不会发送任何项目资料、文档、成果或经营数据。")
        confirmation.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        confirmation.button(QMessageBox.StandardButton.Yes).setText("确认测试")
        confirmation.button(QMessageBox.StandardButton.Cancel).setText("取消")
        if confirmation.exec() != QMessageBox.StandardButton.Yes:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = self.context.models.test_connection(config_id)
        except Exception as exc:
            self.error(exc)
            return
        finally:
            QApplication.restoreOverrideCursor()
        self.info(result)


class ArchivePage(Page):
    def __init__(self, context):
        super().__init__(context, "成果归档与审核资料包", "集中查看当前项目成果版本和自动留版记录，导出专业审核资料并核验原始文件完整性。")
        header = Card()
        project_row = QHBoxLayout()
        self.project_label = label("尚未选择项目", "SectionTitle")
        project_row.addWidget(self.project_label, 1)
        for text, handler, primary in (
            ("打开所选成果", self.open_deliverable, False),
            ("导出审核资料包", self.export_package, True),
            ("校验全部原始资料 SHA-256", self.verify_documents, False),
        ):
            widget = button(text, primary=primary)
            widget.clicked.connect(handler)
            project_row.addWidget(widget)
        header.layout.addLayout(project_row)
        header.layout.addWidget(label("审核资料包不包含经营数据；原始资料是否纳入由用户在导出时明确选择。留版记录用于追溯，不会自动覆盖当前项目。", "Muted"))
        self.layout.addWidget(header)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        deliverable_card = Card("当前项目成果版本")
        self.deliverables = Table(["成果名称", "类型", "版本", "格式", "状态", "创建时间"], stretch=0)
        self.deliverables.doubleClicked.connect(self.open_deliverable)
        deliverable_card.layout.addWidget(self.deliverables)
        splitter.addWidget(deliverable_card)
        version_card = Card("项目留版记录")
        self.versions = Table(["留版对象", "留版原因", "对象标识", "留版时间"], stretch=1)
        version_card.layout.addWidget(self.versions)
        splitter.addWidget(version_card)
        splitter.setSizes([720, 560])
        self.layout.addWidget(splitter, 1)
        self._deliverable_records: dict[str, dict[str, Any]] = {}

    def refresh(self) -> None:
        project = self.context.current_project()
        if not project:
            self.project_label.setText("尚未选择项目")
            self._deliverable_records = {}
            self.deliverables.set_rows([])
            self.versions.set_rows([])
            return
        self.project_label.setText(f"{project['code']} · {project['name']}")
        deliverables = self.context.db.all(
            "SELECT * FROM deliverables WHERE project_id = ? ORDER BY created_at DESC",
            (project["id"],),
        )
        self._deliverable_records = {row["id"]: row for row in deliverables}
        self.deliverables.set_rows(
            [[row["title"], row["kind"], f"V{row['version']}", row["format"], row["status"], row["created_at"]] for row in deliverables],
            [row["id"] for row in deliverables],
        )
        versions = self.context.db.all(
            "SELECT * FROM versions WHERE project_id = ? ORDER BY created_at DESC",
            (project["id"],),
        )
        entity_names = {"project": "项目事实", "engineering_unit": "工程单元", "business": "经营数据"}
        self.versions.set_rows(
            [[entity_names.get(row["entity_type"], row["entity_type"]), row["reason"], row["entity_id"], row["created_at"]] for row in versions],
            [row["id"] for row in versions],
        )

    def open_deliverable(self) -> None:
        record_id = self.deliverables.selected_id()
        record = self._deliverable_records.get(record_id) if record_id else None
        if not record:
            self.error("请先选择一个成果版本")
            return
        path = Path(record["path"])
        if not path.is_file():
            self.error(f"成果文件不存在：{path}")
            return
        open_path(str(path))

    def export_package(self) -> None:
        try:
            project = self.context.require_project()
        except Exception as exc:
            self.error(exc)
            return
        default_path = self.context.paths["exports"] / f"{project['code']}_审核资料包.zip"
        destination, _ = QFileDialog.getSaveFileName(self, "导出审核资料包", str(default_path), "ZIP 压缩包 (*.zip)")
        if not destination:
            return
        choice = QMessageBox.question(
            self,
            "确认原始资料范围",
            "是否在审核资料包中包含项目原始资料？\n\n包含原件便于专业复核，但对外提供前须确认授权和保密要求；不包含时仍保留资料清单及校验信息。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.No,
        )
        if choice == QMessageBox.StandardButton.Cancel:
            return
        try:
            target = self.context.archive.export_package(
                project["id"], destination, include_originals=choice == QMessageBox.StandardButton.Yes,
            )
            self.info(f"审核资料包已导出：\n{target}")
        except Exception as exc:
            self.error(exc)

    def verify_documents(self) -> None:
        try:
            project = self.context.require_project()
            documents = self.context.documents.list(project["id"])
        except Exception as exc:
            self.error(exc)
            return
        if not documents:
            self.info("当前项目尚无原始资料，无需执行文件校验。")
            return
        results: list[str] = []
        failed = 0
        for document in documents:
            try:
                valid = self.context.documents.verify_original(document["id"])
                results.append(f"{document['name']}：{'通过，SHA-256 一致' if valid else '未通过，文件缺失或内容已变化'}")
                failed += 0 if valid else 1
            except Exception as exc:
                failed += 1
                results.append(f"{document['name']}：校验错误（{exc}）")
        summary = f"共校验 {len(documents)} 份资料，{len(documents) - failed} 份通过，{failed} 份未通过。"
        text = summary + "\n\n" + "\n".join(results)
        if failed:
            QMessageBox.warning(self, "SHA-256 校验结果", text)
        else:
            QMessageBox.information(self, "SHA-256 校验结果", text)


class BusinessPage(Page):
    def __init__(self, context):
        super().__init__(context, "项目经营管理", "按当前项目独立核算合同、成本、结算与回款；经营数据与技术事实、专业计算及审核资料分区管理。")
        self.project_label = label("尚未选择项目", "SectionTitle")
        self.layout.addWidget(self.project_label)
        self.layout.addWidget(label("数据边界：本页经营数据仅用于内部经营核算，不进入工程技术成果或审核资料包，也不得作为工程事实、计算参数或审核结论的依据。", "Muted"))

        form_card = Card("当前项目经营表单")
        grid = QGridLayout()
        self.amount_fields: dict[str, QDoubleSpinBox] = {}
        for key in (
            "contract_amount", "quoted_amount", "external_review_cost", "ai_cost",
            "settlement_amount", "received_amount",
        ):
            field = QDoubleSpinBox()
            field.setRange(0, 999_999_999_999.99)
            field.setDecimals(2)
            field.setSuffix(" 元")
            field.valueChanged.connect(self.update_summary)
            self.amount_fields[key] = field
            setattr(self, key, field)
        self.service_scope = QLineEdit()
        self.deadline = QLineEdit()
        self.deadline.setPlaceholderText("合同约定或实际确认的交付期限")
        self.revision_count = QSpinBox()
        self.revision_count.setRange(0, 100000)
        self.invoice_status = QComboBox()
        self.invoice_status.addItems(["未开票", "部分开票", "已开票", "无需开票"])
        fill_form(grid, [
            ("合同金额", self.contract_amount), ("报价金额", self.quoted_amount),
            ("服务范围", self.service_scope), ("服务 / 交付期限", self.deadline),
            ("外部审核费", self.external_review_cost), ("AI 服务费", self.ai_cost),
            ("修改 / 复审次数", self.revision_count), ("结算金额", self.settlement_amount),
            ("开票状态", self.invoice_status), ("已回款", self.received_amount),
        ])
        form_card.layout.addLayout(grid)
        form_card.layout.addWidget(label("经营备注", "Muted"))
        self.notes = QTextEdit()
        self.notes.setMaximumHeight(90)
        form_card.layout.addWidget(self.notes)
        self.save_button = button("保存经营数据", primary=True)
        self.save_button.clicked.connect(self.save)
        form_card.layout.addWidget(self.save_button)
        self.layout.addWidget(form_card)

        summary = QHBoxLayout()
        self.profit_card = StatCard("项目利润", "￥0.00", "结算金额－外部审核费－AI 费")
        self.receivable_card = StatCard("应收款", "￥0.00", "结算金额－已回款")
        summary.addWidget(self.profit_card)
        summary.addWidget(self.receivable_card)
        self.layout.addLayout(summary)
        self.layout.addStretch()

    def refresh(self) -> None:
        project = self.context.current_project()
        if not project:
            self.project_label.setText("尚未选择项目，无法保存经营数据")
            business: dict[str, Any] = {}
        else:
            self.project_label.setText(f"{project['code']} · {project['name']}")
            business = self.context.projects.business(project["id"])
        for key, field in self.amount_fields.items():
            field.setValue(float(business.get(key) or 0))
        self.service_scope.setText(business.get("service_scope") or "")
        self.deadline.setText(business.get("deadline") or "")
        self.revision_count.setValue(int(business.get("revision_count") or 0))
        invoice_status = business.get("invoice_status") or "未开票"
        if self.invoice_status.findText(invoice_status) < 0:
            self.invoice_status.addItem(invoice_status)
        self.invoice_status.setCurrentText(invoice_status)
        self.notes.setPlainText(business.get("notes") or "")
        self.save_button.setEnabled(bool(project) and not project["is_sample"])
        self.update_summary()

    def update_summary(self) -> None:
        profit = self.settlement_amount.value() - self.external_review_cost.value() - self.ai_cost.value()
        receivable = self.settlement_amount.value() - self.received_amount.value()
        self.profit_card.set_value(f"￥{profit:,.2f}")
        self.receivable_card.set_value(f"￥{receivable:,.2f}")

    def save(self) -> None:
        project = self.context.current_project()
        if not project:
            self.error("请先在项目管理中创建或选择一个项目")
            return
        values: dict[str, Any] = {key: field.value() for key, field in self.amount_fields.items()}
        values.update({
            "service_scope": self.service_scope.text().strip(),
            "deadline": self.deadline.text().strip(),
            "revision_count": self.revision_count.value(),
            "invoice_status": self.invoice_status.currentText(),
            "notes": self.notes.toPlainText().strip(),
        })
        try:
            self.context.projects.update_business(project["id"], values)
            self.context.touch()
            self.update_summary()
            self.info("经营数据已保存，并已生成修改前留版记录。")
        except Exception as exc:
            self.error(exc)


class SettingsPage(Page):
    def __init__(self, context):
        super().__init__(context, "系统设置与数据安全", "管理应用数据目录、SQLite 完整性与本地备份；恢复备份会关闭当前数据库并要求重新启动。")
        data_card = Card("应用数据与本地存储")
        root_row = QHBoxLayout()
        self.root_path = QLineEdit()
        self.root_path.setReadOnly(True)
        root_row.addWidget(self.root_path, 1)
        open_root = button("打开数据目录")
        open_root.clicked.connect(self.open_data_root)
        root_row.addWidget(open_root)
        data_card.layout.addLayout(root_row)
        macos_path = Path.home() / "Library" / "Application Support" / APP_NAME
        data_card.layout.addWidget(label(f"macOS 默认数据目录：{macos_path}。可通过 DYSWC_DATA_DIR 环境变量指定其他本机目录。", "Muted"))
        data_card.layout.addWidget(label("本地存储：项目数据库、原始资料、成果版本和备份均保存在本机应用数据目录；除明确导出、创建备份或确认在线 AI 调用外，不会自动上传项目资料。", "Muted"))
        data_card.layout.addWidget(label("在线 AI 人工确认：每次在线复核发送前均须确认供应商、模型、API 地址和上传范围。AI 输出仅作辅助，必须由专业人员复核，不替代签字签章或行政审查。", "Muted"))
        self.layout.addWidget(data_card)

        database_card = Card("数据库完整性")
        integrity_row = QHBoxLayout()
        check = button("运行 SQLite integrity_check")
        check.clicked.connect(self.check_integrity)
        integrity_row.addWidget(check)
        self.integrity_result = label("尚未检查", "Muted")
        integrity_row.addWidget(self.integrity_result, 1)
        database_card.layout.addLayout(integrity_row)
        self.layout.addWidget(database_card)

        backup_card = Card("本地备份与恢复")
        backup_row = QHBoxLayout()
        create = button("创建备份文件", primary=True)
        create.clicked.connect(self.create_backup)
        backup_row.addWidget(create)
        restore = button("从备份恢复", danger=True)
        restore.clicked.connect(self.restore_backup)
        backup_row.addWidget(restore)
        backup_row.addStretch()
        backup_card.layout.addLayout(backup_row)
        backup_card.layout.addWidget(label("备份包含数据库、项目档案和导出成果，并逐项记录SHA-256与大小；API密钥及本机密钥文件不纳入备份，换机恢复后须重新录入。恢复会替换当前数据库与档案；系统会先自动生成恢复前备份，完成后必须重新启动应用。", "Muted"))
        self.layout.addWidget(backup_card)
        self.layout.addStretch()

    def refresh(self) -> None:
        self.root_path.setText(str(self.context.paths["root"]))

    def open_data_root(self) -> None:
        open_path(str(self.context.paths["root"]))

    def check_integrity(self) -> None:
        try:
            result = self.context.db.integrity_check()
            if result.casefold() == "ok":
                self.integrity_result.setText("integrity_check：ok，数据库结构完整。")
            else:
                self.integrity_result.setText(f"integrity_check：{result}")
                self.error(f"SQLite 完整性检查未通过：\n{result}")
        except Exception as exc:
            self.integrity_result.setText("检查失败")
            self.error(exc)

    def create_backup(self) -> None:
        default_path = self.context.paths["backups"] / "东营水保平台备份.zip"
        destination, _ = QFileDialog.getSaveFileName(self, "创建本地备份", str(default_path), "ZIP 压缩包 (*.zip)")
        if not destination:
            return
        try:
            target = self.context.backups.create(destination)
            self.info(f"本地备份已创建：\n{target}")
        except Exception as exc:
            self.error(exc)

    def restore_backup(self) -> None:
        source, _ = QFileDialog.getOpenFileName(self, "选择要恢复的备份", str(self.context.paths["backups"]), "ZIP 压缩包 (*.zip)")
        if not source:
            return
        try:
            manifest = self.context.backups.inspect(source)
        except Exception as exc:
            self.error(exc)
            return
        confirmation = QMessageBox(self)
        confirmation.setWindowTitle("强确认：恢复并替换全部数据")
        confirmation.setIcon(QMessageBox.Icon.Warning)
        confirmation.setText("确定使用所选备份替换当前数据库与项目档案吗？")
        confirmation.setInformativeText(
            f"备份创建时间：{manifest.get('created_at', '未记录')}\n\n"
            "此操作会替换当前数据库、项目原始资料与成果档案，当前未备份的修改将被覆盖。"
            "执行恢复前会自动生成恢复前备份。完成后必须重新启动应用，请勿在恢复过程中关闭窗口。"
        )
        confirmation.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        confirmation.button(QMessageBox.StandardButton.Yes).setText("我已理解，确认替换并恢复")
        confirmation.button(QMessageBox.StandardButton.Cancel).setText("取消")
        confirmation.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if confirmation.exec() != QMessageBox.StandardButton.Yes:
            return
        try:
            safety = self.context.backups.restore_and_close(source)
        except Exception as exc:
            self.error(exc)
            return
        QMessageBox.information(
            self,
            "恢复完成，请重新启动",
            f"备份已恢复，当前数据库连接已关闭。\n恢复前自动备份：{safety}\n\n请点击“确定”退出应用，然后重新启动。",
        )
        QApplication.quit()
