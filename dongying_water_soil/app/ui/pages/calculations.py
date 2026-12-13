from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from PySide6.QtWidgets import (
    QComboBox, QDialog, QFormLayout, QHBoxLayout, QInputDialog, QLineEdit,
    QMessageBox, QPushButton, QStackedWidget, QTableWidget, QTableWidgetItem,
    QTabWidget, QTextEdit, QVBoxLayout, QWidget,
)

from app.constants import CALCULATION_NAMES
from app.ui.widgets import Card, Page, Table, button, label


class CalculationsPage(Page):
    def __init__(self, context):
        super().__init__(context, "专业技术计算", "独立Python公式计算 + 独立路径复核 + 人工确认；AI不参与关键工程数值的产生。")
        self.banner = Card()
        self.project_label = label("尚未选择项目", "SectionTitle")
        self.banner.layout.addWidget(self.project_label)
        self.banner.layout.addWidget(label("所有参数均须来自真实资料。空白、负数、缺失来源和异常单位不会被自动补齐。计算结果保存后仍默认为“待人工确认”。", "Muted"))
        self.layout.addWidget(self.banner)
        self.tabs = QTabWidget()
        self.layout.addWidget(self.tabs)
        self._land_tab()
        self._earthwork_tab()
        self._erosion_tab()
        self._indicator_tab()
        self._measure_tab()
        self._hydraulic_tab()
        self._investment_tab()
        self._history_tab()
        self.result = QTextEdit()
        self.result.setReadOnly(True)
        self.result.setMaximumHeight(190)
        self.result.setPlaceholderText("计算结果、公式、单位、参数来源和独立复核状态将在这里显示。")
        self.layout.addWidget(self.result)
        self.context.project_changed.connect(lambda _: self.refresh())

    @staticmethod
    def _number(widget: QLineEdit, title: str, allow_zero: bool = True) -> float:
        text = widget.text().strip()
        if not text:
            raise ValueError(f"请填写{title}；未知参数不能由软件猜测")
        try:
            value = float(text)
        except ValueError as exc:
            raise ValueError(f"{title}必须是数字") from exc
        if value < 0 or (not allow_zero and value == 0):
            raise ValueError(f"{title}必须{'大于' if not allow_zero else '大于等于'}0")
        return value

    def _simple_tab(self, name: str, description: str, fields: list[tuple[str, str]], action: Callable[[dict[str, float], str], dict]) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(label(description, "Muted"))
        form = QFormLayout()
        edits: dict[str, QLineEdit] = {}
        for key, title in fields:
            edits[key] = QLineEdit()
            edits[key].setPlaceholderText("必填，未知请返回资料诊断")
            form.addRow(title, edits[key])
        source = QLineEdit()
        source.setPlaceholderText("参数来源：文件名、图号、资料页码或专业确认记录（必填）")
        form.addRow("参数来源 *", source)
        layout.addLayout(form)

        def run() -> None:
            try:
                values = {key: self._number(widget, title, allow_zero=key not in {"years", "height", "length", "bottom", "area_km2", "area", "hydraulic_radius", "slope", "roughness"}) for (key, title), widget in zip(fields, edits.values())}
                record = action(values, source.text().strip())
                self.show_record(record)
                self.context.touch()
                self.refresh_history()
            except Exception as exc:
                self.error(exc)

        run_button = button("执行计算并保存", primary=True)
        run_button.clicked.connect(run)
        layout.addWidget(run_button)
        layout.addStretch()
        self.tabs.addTab(page, name)

    def _land_tab(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(label("汇总当前项目中“已人工确认”的工程单元；未确认单元不参与。总占地与永久+临时拆分不一致时保留警告。", "Muted"))
        source = QLineEdit()
        source.setPlaceholderText("汇总依据或本次核查记录（必填）")
        layout.addWidget(source)

        def run() -> None:
            try:
                project = self.context.require_project()
                record = self.context.calculations.land_summary(project["id"], source.text().strip())
                self.show_record(record)
                self.context.touch()
                self.refresh_history()
            except Exception as exc:
                self.error(exc)
        run_button = button("汇总已确认占地", primary=True)
        run_button.clicked.connect(run)
        layout.addWidget(run_button)
        layout.addStretch()
        self.tabs.addTab(page, "工程占地")

    def _earthwork_tab(self) -> None:
        self._simple_tab(
            "土石方平衡", "统一采用m³。平衡：挖方+借方+调入 = 填方+弃方+调出；表土单独核对，不与一般土石方混算。",
            [("excavation", "总挖方（m³）"), ("fill", "总填方（m³）"), ("borrow", "借方（m³）"), ("discard", "弃方（m³）"),
             ("transfer_in", "调入（m³）"), ("transfer_out", "调出（m³）"), ("topsoil_strip", "表土剥离（m³）"), ("topsoil_reuse", "表土回覆（m³）")],
            lambda values, source: self.context.calculations.earthwork(self.context.require_project()["id"], values, source),
        )

    def _erosion_tab(self) -> None:
        self._simple_tab(
            "水土流失预测", "W = F × M × T。F由hm²换算为km²，M单位为t/(km²·a)，T为年；新增量使用扰动后与背景模数之差。模数和时段必须由资料或专业确认支持。",
            [("area_hm2", "预测面积（hm²）"), ("background_modulus", "原地貌侵蚀模数"), ("disturbed_modulus", "扰动后侵蚀模数"), ("years", "预测时段（a）")],
            lambda values, source: self.context.calculations.erosion(self.context.require_project()["id"], values, source),
        )

    def _indicator_tab(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(label("每项指标单独保存分子、分母、来源、目标和达标结果。土壤流失控制比为比值，其余五项为百分数。", "Muted"))
        self.indicator = QComboBox()
        definitions = [
            ("水土流失治理度（%）", "control_degree", "treated", "eroded", "治理达标面积", "水土流失总面积"),
            ("土壤流失控制比", "control_ratio", "allowable", "after", "容许土壤流失量/模数", "治理后土壤流失量/模数"),
            ("渣土防护率（%）", "residue_protection", "protected", "total", "实际防护渣土量", "渣土总量"),
            ("表土保护率（%）", "topsoil_protection", "protected", "total", "实际保护表土量", "可剥离表土总量"),
            ("林草植被恢复率（%）", "vegetation_recovery", "recovered", "recoverable", "已恢复林草面积", "可恢复林草面积"),
            ("林草覆盖率（%）", "vegetation_coverage", "vegetation", "total_area", "林草植被面积", "项目建设区面积"),
        ]
        self.indicator_definitions = definitions
        for item in definitions:
            self.indicator.addItem(item[0])
        layout.addWidget(self.indicator)
        form = QFormLayout()
        self.indicator_first = QLineEdit()
        self.indicator_second = QLineEdit()
        self.indicator_target = QLineEdit()
        self.indicator_source = QLineEdit()
        form.addRow("分子/容许值", self.indicator_first)
        form.addRow("分母/治理后值", self.indicator_second)
        form.addRow("目标值（按适用标准确认）", self.indicator_target)
        form.addRow("参数来源 *", self.indicator_source)
        layout.addLayout(form)
        self.indicator.currentIndexChanged.connect(self._indicator_labels)
        self._indicator_labels()

        def run() -> None:
            try:
                _, key, first, second, first_title, second_title = definitions[self.indicator.currentIndex()]
                values = {first: self._number(self.indicator_first, first_title), second: self._number(self.indicator_second, second_title)}
                record = self.context.calculations.indicator(
                    self.context.require_project()["id"], key, values,
                    self._number(self.indicator_target, "目标值"), self.indicator_source.text().strip(),
                )
                self.show_record(record)
                self.context.touch()
                self.refresh_history()
            except Exception as exc:
                self.error(exc)
        run_button = button("计算防治指标", primary=True)
        run_button.clicked.connect(run)
        layout.addWidget(run_button)
        layout.addStretch()
        self.tabs.addTab(page, "防治指标")

    def _indicator_labels(self) -> None:
        definition = self.indicator_definitions[self.indicator.currentIndex()]
        form = self.indicator_first.parentWidget()
        self.indicator_first.setPlaceholderText(definition[4])
        self.indicator_second.setPlaceholderText(definition[5])

    def _measure_tab(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(label("排水沟按梯形断面：V = L × (b + m×h) × h；种植数量向上取整。所有尺寸必须来自真实设计。", "Muted"))
        self.measure_kind = QComboBox()
        kinds = [
            ("排水沟挖方（m³）", "drainage_ditch", [("length", "长度L（m）"), ("bottom", "底宽b（m）"), ("height", "沟深h（m）"), ("side_slope", "边坡系数m")]),
            ("土地整治面积（hm²）", "land_treatment", [("area_hm2", "整治面积（hm²）")]),
            ("植物栽植数量（株）", "planting", [("area_hm2", "种植面积（hm²）"), ("row_spacing", "行距（m）"), ("plant_spacing", "株距（m）")]),
            ("播种量（kg）", "seeding", [("area_hm2", "播种面积（hm²）"), ("rate_kg_hm2", "播种定额（kg/hm²）")]),
            ("临时苫盖（m²）", "temporary_cover", [("length", "长度（m）"), ("width", "宽度（m）")]),
            ("表土剥离量（m³）", "topsoil_stripping", [("area_hm2", "可剥离净面积（hm²）"), ("thickness_m", "平均剥离厚度（m）")]),
            ("矩形沉沙池几何容积（m³）", "sediment_basin", [("length", "池内净长（m）"), ("width", "池内净宽（m）"), ("depth", "有效深度（m）")]),
            ("坡面防护面积（m²）", "slope_protection", [("length", "坡面走向长度（m）"), ("slope_length", "实际斜面长度（m）")]),
        ]
        self.measure_definitions = kinds
        for kind in kinds:
            self.measure_kind.addItem(kind[0])
        layout.addWidget(self.measure_kind)
        self.measure_stack = QStackedWidget()
        self.measure_edits: list[dict[str, QLineEdit]] = []
        for _, _, fields in kinds:
            panel = QWidget()
            form = QFormLayout(panel)
            edits = {}
            for key, title in fields:
                edits[key] = QLineEdit()
                form.addRow(title, edits[key])
            self.measure_edits.append(edits)
            self.measure_stack.addWidget(panel)
        self.measure_kind.currentIndexChanged.connect(self.measure_stack.setCurrentIndex)
        layout.addWidget(self.measure_stack)
        self.measure_source = QLineEdit()
        self.measure_source.setPlaceholderText("设计图纸、尺寸及工程量依据 *")
        layout.addWidget(self.measure_source)

        def run() -> None:
            try:
                index = self.measure_kind.currentIndex()
                _, key, fields = kinds[index]
                values = {field: self._number(self.measure_edits[index][field], title, allow_zero=field == "side_slope") for field, title in fields}
                record = self.context.calculations.measure(self.context.require_project()["id"], key, values, self.measure_source.text().strip())
                self.show_record(record)
                self.context.touch()
                self.refresh_history()
            except Exception as exc:
                self.error(exc)
        run_button = button("计算措施工程量", primary=True)
        run_button.clicked.connect(run)
        layout.addWidget(run_button)
        self.tabs.addTab(page, "措施工程量")

    def _hydraulic_tab(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        sub = QTabWidget()
        layout.addWidget(sub)
        rational = QWidget()
        form = QFormLayout(rational)
        fields = {}
        for key, title in (("runoff_coefficient", "径流系数φ"), ("rainfall_mm_h", "设计雨强i（mm/h）"), ("area_km2", "汇水面积F（km²）")):
            fields[key] = QLineEdit()
            form.addRow(title, fields[key])
        source = QLineEdit()
        form.addRow("水文参数来源 *", source)

        def run_rational() -> None:
            try:
                values = {key: self._number(widget, title, allow_zero=key == "runoff_coefficient") for (key, title), widget in zip((("runoff_coefficient", "径流系数"), ("rainfall_mm_h", "设计雨强"), ("area_km2", "汇水面积")), fields.values())}
                if not 0 <= values["runoff_coefficient"] <= 1:
                    raise ValueError("径流系数应位于0至1之间")
                record = self.context.calculations.hydraulic_rational(self.context.require_project()["id"], values, source.text().strip())
                self.show_record(record)
                self.context.touch()
                self.refresh_history()
            except Exception as exc:
                self.error(exc)
        run = button("推理公式计算设计流量", primary=True)
        run.clicked.connect(run_rational)
        form.addRow(run)
        sub.addTab(rational, "推理公式 Q=0.278φiF")

        manning = QWidget()
        manning_form = QFormLayout(manning)
        manning_fields = {}
        for key, title in (("roughness", "糙率n"), ("area", "过水断面A（m²）"), ("hydraulic_radius", "水力半径R（m）"), ("slope", "水力坡度S（小数）")):
            manning_fields[key] = QLineEdit()
            manning_form.addRow(title, manning_fields[key])
        manning_source = QLineEdit()
        manning_form.addRow("设计及断面来源 *", manning_source)

        def run_manning() -> None:
            try:
                values = {key: self._number(widget, title, allow_zero=False) for (key, title), widget in zip((("roughness", "糙率"), ("area", "过水断面"), ("hydraulic_radius", "水力半径"), ("slope", "水力坡度")), manning_fields.values())}
                record = self.context.calculations.hydraulic_manning(self.context.require_project()["id"], values, manning_source.text().strip())
                self.show_record(record)
                self.context.touch()
                self.refresh_history()
            except Exception as exc:
                self.error(exc)
        manning_run = button("曼宁公式校核过水能力", primary=True)
        manning_run.clicked.connect(run_manning)
        manning_form.addRow(manning_run)
        sub.addTab(manning, "曼宁公式过水能力")

        trapezoid = QWidget()
        trapezoid_form = QFormLayout(trapezoid)
        trapezoid_fields = {}
        trapezoid_definitions = (
            ("bottom", "渠底宽b（m）"),
            ("side_slope", "边坡系数m"),
            ("water_depth", "校核水深h（m）"),
            ("roughness", "糙率n"),
            ("slope", "水力坡度S（小数）"),
        )
        for key, title in trapezoid_definitions:
            trapezoid_fields[key] = QLineEdit()
            trapezoid_form.addRow(title, trapezoid_fields[key])
        trapezoid_source = QLineEdit()
        trapezoid_form.addRow("断面、水深及糙率来源 *", trapezoid_source)

        def run_trapezoid() -> None:
            try:
                values = {
                    key: self._number(
                        trapezoid_fields[key], title,
                        allow_zero=key in {"side_slope", "slope"},
                    )
                    for key, title in trapezoid_definitions
                }
                record = self.context.calculations.hydraulic_trapezoid(
                    self.context.require_project()["id"], values, trapezoid_source.text().strip()
                )
                self.show_record(record)
                self.context.touch()
                self.refresh_history()
            except Exception as exc:
                self.error(exc)
        trapezoid_run = button("计算梯形明渠均匀流", primary=True)
        trapezoid_run.clicked.connect(run_trapezoid)
        trapezoid_form.addRow(trapezoid_run)
        sub.addTab(trapezoid, "梯形明渠 A/P/R/Q")
        self.tabs.addTab(page, "水力计算")

    def _investment_tab(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(label("每条单价必须有价格依据和适用时间。费用单位统一为元，预备费费率为百分数。", "Muted"))
        self.investment_items = Table(["费用名称", "类别", "工程量", "单价（元）", "价格依据/适用时间"], stretch=4)
        self.investment_items.setEditTriggers(QTableWidget.EditTrigger.DoubleClicked)
        layout.addWidget(self.investment_items)
        actions = QHBoxLayout()
        add = button("添加费用行")
        remove = button("移除费用行")
        add.clicked.connect(self._add_investment_row)
        remove.clicked.connect(lambda: self.investment_items.removeRow(self.investment_items.currentRow()))
        actions.addWidget(add)
        actions.addWidget(remove)
        actions.addStretch()
        layout.addLayout(actions)
        form = QFormLayout()
        self.independent_fee = QLineEdit()
        self.contingency_rate = QLineEdit()
        self.compensation = QLineEdit()
        self.investment_source = QLineEdit()
        form.addRow("独立费用合计（元）", self.independent_fee)
        form.addRow("预备费率（%）", self.contingency_rate)
        form.addRow("水土保持补偿费（元）", self.compensation)
        form.addRow("费用总体依据 *", self.investment_source)
        layout.addLayout(form)

        def run() -> None:
            try:
                items = []
                for row in range(self.investment_items.rowCount()):
                    values = [self.investment_items.item(row, column).text().strip() if self.investment_items.item(row, column) else "" for column in range(5)]
                    if not any(values):
                        continue
                    if not all(values):
                        raise ValueError(f"第{row + 1}行费用信息不完整")
                    items.append({"name": values[0], "category": values[1], "quantity": float(values[2]), "unit_price": float(values[3]), "source": values[4]})
                values = {
                    "items": items,
                    "independent_fee": self._number(self.independent_fee, "独立费用"),
                    "contingency_rate": self._number(self.contingency_rate, "预备费率"),
                    "compensation": self._number(self.compensation, "补偿费"),
                }
                record = self.context.calculations.investment(self.context.require_project()["id"], values, self.investment_source.text().strip())
                self.show_record(record)
                self.context.touch()
                self.refresh_history()
            except Exception as exc:
                self.error(exc)
        investment_run = button("计算并保存投资估算", primary=True)
        investment_run.clicked.connect(run)
        layout.addWidget(investment_run)
        self.tabs.addTab(page, "投资估算")
        self._add_investment_row()

    def _add_investment_row(self) -> None:
        row = self.investment_items.rowCount()
        self.investment_items.insertRow(row)
        for column in range(5):
            self.investment_items.setItem(row, column, QTableWidgetItem(""))

    def _history_tab(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.history = Table(["时间", "计算模块", "公式版本", "独立复核", "人工确认"], stretch=1)
        self.history.itemSelectionChanged.connect(self.show_selected)
        layout.addWidget(self.history)
        confirm = button("确认所选结果已完成人工复核")
        confirm.clicked.connect(self.confirm_record)
        layout.addWidget(confirm)
        self.tabs.addTab(page, "计算记录与复核")

    def show_record(self, record: dict) -> None:
        self.result.setPlainText(
            f"模块：{CALCULATION_NAMES.get(record['module'], record['module'])}\n公式：{record['formula']}（{record['formula_version']}）\n"
            f"独立复核：{record['status']}；人工状态：{record['review_status']}\n\n输入：\n{json.dumps(json.loads(record['input_json']), ensure_ascii=False, indent=2)}\n\n"
            f"结果：\n{json.dumps(json.loads(record['result_json']), ensure_ascii=False, indent=2)}\n\n来源：\n{json.dumps(json.loads(record['sources_json']), ensure_ascii=False, indent=2)}"
        )

    def show_selected(self) -> None:
        record_id = self.history.selected_id()
        if record_id:
            self.show_record(self.context.db.get("calculation_records", record_id))

    def refresh_history(self) -> None:
        if not self.context.current_project_id:
            self.history.set_rows([])
            return
        records = self.context.calculations.list_records(self.context.current_project_id)
        self.history.set_rows(
            [[row["created_at"], CALCULATION_NAMES.get(row["module"], row["module"]), row["formula_version"], row["status"], row["review_status"]] for row in records],
            [row["id"] for row in records],
        )

    def refresh(self) -> None:
        project = self.context.current_project()
        self.project_label.setText(f"{project['code']} · {project['name']}" if project else "尚未选择项目")
        self.refresh_history()

    def confirm_record(self) -> None:
        record_id = self.history.selected_id()
        if record_id:
            try:
                self.context.calculations.confirm(record_id)
                self.context.touch()
                self.refresh_history()
            except Exception as exc:
                self.error(exc)
