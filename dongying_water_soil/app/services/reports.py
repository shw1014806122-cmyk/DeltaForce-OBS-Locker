from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.constants import CALCULATION_NAMES, DELIVERABLE_NAMES
from app.database import Database, utc_now
from app.paths import ensure_data_layout
from app.services.diagnostics import DiagnosisService


def display(value: Any, unit: str = "") -> str:
    if value is None or str(value).strip() == "":
        return "未提供"
    if isinstance(value, float):
        return f"{value:.4f}".rstrip("0").rstrip(".") + unit
    return f"{value}{unit}"


class ReportService:
    def __init__(self, db: Database):
        self.db = db
        self.paths = ensure_data_layout()

    @staticmethod
    def _font_name() -> str:
        if sys.platform == "darwin":
            return "PingFang SC"
        if sys.platform == "win32":
            return "Microsoft YaHei"
        return "Noto Sans CJK SC"

    def _document(self, project: dict[str, Any], title: str) -> Document:
        doc = Document()
        section = doc.sections[0]
        section.top_margin = Cm(2.2)
        section.bottom_margin = Cm(2.0)
        section.left_margin = Cm(2.4)
        section.right_margin = Cm(2.2)
        font_name = self._font_name()
        normal = doc.styles["Normal"]
        normal.font.name = font_name
        normal.font.size = Pt(10.5)
        normal._element.rPr.rFonts.set(qn("w:eastAsia"), font_name)
        for style_name in ("Title", "Heading 1", "Heading 2"):
            style = doc.styles[style_name]
            style.font.name = font_name
            style._element.rPr.rFonts.set(qn("w:eastAsia"), font_name)
            style.font.color.rgb = RGBColor(21, 62, 70)
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = paragraph.add_run(title)
        run.bold = True
        run.font.size = Pt(20)
        run.font.name = font_name
        run._element.rPr.rFonts.set(qn("w:eastAsia"), font_name)
        subtitle = doc.add_paragraph()
        subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
        subtitle.add_run(f"{project['code']}\n工作稿 · 本地规则生成 · 未经专业人员审核").italic = True
        doc.add_paragraph(
            "真实性声明：本文件仅引用项目档案中已录入的数据。未提供的信息统一标注“未提供”或“待补充”，"
            "不得据此推定工程事实、监测活动或验收结论。正式使用前须核对原始资料并完成必要专业审核。"
        )
        return doc

    @staticmethod
    def _table(doc: Document, headers: list[str], rows: list[list[Any]]) -> None:
        table = doc.add_table(rows=1, cols=len(headers))
        table.style = "Table Grid"
        for index, header in enumerate(headers):
            table.rows[0].cells[index].text = header
        for values in rows:
            cells = table.add_row().cells
            for index, value in enumerate(values):
                cells[index].text = display(value)
        for cell in table.rows[0].cells:
            for run in cell.paragraphs[0].runs:
                run.bold = True

    def _base_rows(self, project: dict[str, Any]) -> list[list[Any]]:
        return [
            ["项目编号", project["code"], "项目名称", project["name"]],
            ["建设单位", project["client"], "建设性质", project["nature"]],
            ["建设地点", project["location"], "所属区域", project["region"]],
            ["工程类型", project["project_type"], "建设规模", project["scale"]],
            ["经度", display(project["longitude"]), "纬度", display(project["latitude"])],
            ["总占地", display(project["land_area"], " hm²"), "挖填土石方总量", display(project["earthwork_volume"], " m³")],
            ["计划工期", f"{display(project['start_date'])} 至 {display(project['end_date'])}", "数据版本", project["version"]],
        ]

    def _units(self, project_id: str) -> list[dict[str, Any]]:
        return self.db.all("SELECT * FROM engineering_units WHERE project_id = ? ORDER BY created_at", (project_id,))

    def _calculations(self, project_id: str) -> list[dict[str, Any]]:
        rows = self.db.all(
            "SELECT * FROM calculation_records WHERE project_id = ? ORDER BY created_at DESC", (project_id,)
        )
        for row in rows:
            row["input"] = json.loads(row["input_json"])
            row["result"] = json.loads(row["result_json"])
            row["sources"] = json.loads(row["sources_json"])
        return rows

    def quality_checks(self, kind: str, project_id: str) -> list[tuple[str, str]]:
        project = self.db.get("projects", project_id)
        if not project:
            raise ValueError("项目不存在")
        docs = self.db.all("SELECT status FROM documents WHERE project_id = ?", (project_id,))
        units = self._units(project_id)
        calcs = self._calculations(project_id)
        checks: list[tuple[str, str]] = []
        if not project["content"]:
            checks.append(("重要", "建设内容未填写，工程分析缺少事实基础。"))
        if not docs:
            checks.append(("重要", "未上传原始资料，所有结论均需补证。"))
        if any(row["status"] != "已确认可用" for row in docs):
            checks.append(("一般", "存在尚未人工确认可用的资料。"))
        if not units or any(not row["confirmed"] for row in units):
            checks.append(("重要", "工程单元缺失或尚未全部人工确认。"))
        if any(row["status"] != "独立复核通过" for row in calcs):
            checks.append(("重大", "存在未通过独立复核的计算，不得引用为正式结果。"))
        if kind == "plan_book":
            if project["land_area"] is None or project["earthwork_volume"] is None:
                checks.append(("重大", "占地或挖填土石方总量缺失，方案书规模与成果适用性未核清。"))
            if not calcs:
                checks.append(("重要", "尚无专业计算记录，预测、措施与投资章节不能形成定量结论。"))
        elif kind == "plan_table":
            diagnosis = DiagnosisService(self.db).classify(project["land_area"], project["earthwork_volume"])
            if diagnosis["type"] != "水土保持方案报告表（预判）":
                checks.append(("重大", f"当前预判为“{diagnosis['type']}”，不得直接按报告表定稿。"))
        elif kind == "monitoring":
            records = self.monitoring_records(project_id)
            if not records:
                checks.append(("重大", "没有实际监测记录，不得编写已开展监测工作或监测结论。"))
            if any(not row["confirmed"] for row in records):
                checks.append(("重要", "存在未经人工确认的现场监测记录。"))
            if any(not row["photo_path"] for row in records):
                checks.append(("一般", "部分监测记录未关联现场照片，应说明证据缺口。"))
        elif kind == "acceptance":
            records = self.acceptance_records(project_id)
            if not records:
                checks.append(("重大", "没有措施核查记录，不得形成设施验收结论。"))
            if any(row["status"] != "已复核" for row in records):
                checks.append(("重要", "存在待核查或待整改的验收项目。"))
        if not checks:
            checks.append(("通过", "当前规则检查未发现缺项；仍须外部专业人员审核，不代表行政审批或验收通过。"))
        return checks

    def generate(self, kind: str, project_id: str) -> dict[str, Any]:
        if kind not in DELIVERABLE_NAMES:
            raise ValueError("未知成果类型")
        project = self.db.get("projects", project_id)
        if not project:
            raise ValueError("项目不存在")
        version = self.db.one(
            "SELECT COALESCE(MAX(version), 0) + 1 AS next_version FROM deliverables WHERE project_id = ? AND kind = ?",
            (project_id, kind),
        )["next_version"]
        folder = self.paths["exports"] / project_id / kind
        folder.mkdir(parents=True, exist_ok=True)
        extension = "xlsx" if kind == "plan_table" else "docx"
        path = folder / f"{project['code']}_{kind}_V{version}.{extension}"
        if kind == "plan_book":
            self._plan_book(project, path)
        elif kind == "plan_table":
            self._plan_table(project, path)
        elif kind == "monitoring":
            self._monitoring(project, path)
        else:
            self._acceptance(project, path)
        title = f"{project['name']}—{DELIVERABLE_NAMES[kind]} V{version}"
        record_id = self.db.insert(
            "deliverables",
            {
                "project_id": project_id, "kind": kind, "title": title, "path": str(path),
                "version": version, "format": extension.upper(), "created_at": utc_now(),
            },
        )
        self.db.snapshot(
            project_id, "deliverable", record_id,
            {"project": project, "kind": kind, "path": str(path), "quality_checks": self.quality_checks(kind, project_id)},
            f"生成{title}",
        )
        self.db.log("生成成果工作稿", title, project_id)
        return self.db.get("deliverables", record_id)

    def _add_common_checks(self, doc: Document, kind: str, project_id: str) -> None:
        doc.add_heading("质量核查与责任边界", level=1)
        self._table(doc, ["级别", "检查事项"], [list(item) for item in self.quality_checks(kind, project_id)])
        doc.add_paragraph("本页检查结果由确定性规则产生，不等同于AI审核、外部专业人员签字或主管部门审查。")

    def _plan_book(self, project: dict[str, Any], path: Path) -> None:
        doc = self._document(project, "水土保持方案报告书")
        doc.add_heading("1 综合说明", level=1)
        doc.add_paragraph("本章数据来自项目基本信息档案；未提供字段不作推断。")
        self._table(doc, ["字段", "内容", "字段", "内容"], self._base_rows(project))
        doc.add_heading("2 项目概况与工程组成", level=1)
        doc.add_paragraph("建设内容：" + display(project["content"]))
        units = self._units(project["id"])
        self._table(
            doc, ["工程单元", "类型", "数据阶段", "总占地(hm²)", "永久(hm²)", "临时(hm²)", "确认状态"],
            [[u["name"], u["unit_type"], u["data_stage"], display(u["total_area"]), display(u["permanent_area"]), display(u["temporary_area"]), "已确认" if u["confirmed"] else "待确认"] for u in units],
        )
        if not units:
            doc.add_paragraph("未建立工程单元，工程布置、占地分区与土石方流向待补充。")
        doc.add_heading("3 项目区自然条件", level=1)
        doc.add_paragraph("区域知识库中的东营自然条件仅作为检索背景。正式报告须引用适用于项目位置的有效资料，并完成现场调查核对；本工作稿不自动套用区域参数。")
        doc.add_heading("4 工程占地与土石方", level=1)
        doc.add_paragraph("项目总占地：" + display(project["land_area"], " hm²") + "；挖填土石方总量：" + display(project["earthwork_volume"], " m³") + "。")
        self._calculation_sections(doc, project["id"])
        doc.add_heading("5 防治责任范围与措施体系", level=1)
        doc.add_paragraph("应依据实际工程边界、扰动范围和有效设计划分防治分区。工程措施、植物措施和临时措施的位置、尺寸及工程量未录入时均为待补充，本程序不虚构措施。")
        doc.add_heading("6 监测、投资与实施要求", level=1)
        doc.add_paragraph("监测范围、频次、点位和投资须由项目实际、有效依据及已确认工程量形成。没有现场记录不得编写监测结论，没有单价依据不得形成正式投资。")
        doc.add_heading("7 资料来源", level=1)
        self._source_sections(doc, project["id"])
        self._add_common_checks(doc, "plan_book", project["id"])
        doc.save(path)

    def _calculation_sections(self, doc: Document, project_id: str) -> None:
        calculations = self._calculations(project_id)
        if not calculations:
            doc.add_paragraph("尚无已保存的专业计算记录。")
            return
        self._table(
            doc, ["计算模块", "公式", "结果", "复核状态", "人工确认"],
            [[CALCULATION_NAMES.get(c["module"], c["module"]), c["formula"], json.dumps(c["result"], ensure_ascii=False), c["status"], c["review_status"]] for c in calculations],
        )

    def _source_sections(self, doc: Document, project_id: str) -> None:
        docs = self.db.all("SELECT name, category, sha256, status FROM documents WHERE project_id = ?", (project_id,))
        if docs:
            self._table(doc, ["资料", "类别", "SHA-256", "状态"], [[d["name"], d["category"], d["sha256"], d["status"]] for d in docs])
        else:
            doc.add_paragraph("未上传原始资料。")

    def _plan_table(self, project: dict[str, Any], path: Path) -> None:
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "方案表工作稿"
        sheet.append(["水土保持方案报告表（工作稿）"])
        sheet.merge_cells("A1:D1")
        sheet.append(["未经原始资料核验及专业人员审核，不得作为正式报审成果"])
        sheet.merge_cells("A2:D2")
        sheet.append(["字段", "内容", "字段", "内容"])
        for row in self._base_rows(project):
            sheet.append(row)
        sheet.append(["建设内容", project["content"] or "未提供"])
        sheet.merge_cells(start_row=sheet.max_row, start_column=2, end_row=sheet.max_row, end_column=4)
        diagnosis = DiagnosisService(self.db).classify(project["land_area"], project["earthwork_volume"])
        sheet.append(["成果类型预判", diagnosis["type"], "资料可信度", diagnosis["confidence"]])
        sheet.append(["判断依据", diagnosis["basis"]])
        sheet.merge_cells(start_row=sheet.max_row, start_column=2, end_row=sheet.max_row, end_column=4)
        unit_sheet = workbook.create_sheet("工程单元")
        unit_sheet.append(["名称", "类型", "阶段", "总占地(hm²)", "永久(hm²)", "临时(hm²)", "扰动(hm²)", "来源", "确认状态"])
        for unit in self._units(project["id"]):
            unit_sheet.append([unit["name"], unit["unit_type"], unit["data_stage"], unit["total_area"], unit["permanent_area"], unit["temporary_area"], unit["disturbed_area"], unit["source_note"], "已确认" if unit["confirmed"] else "待确认"])
        calc_sheet = workbook.create_sheet("计算引用")
        calc_sheet.append(["模块", "输入", "结果", "公式", "公式版本", "来源", "复核", "人工确认"])
        for calc in self._calculations(project["id"]):
            calc_sheet.append([CALCULATION_NAMES.get(calc["module"], calc["module"]), json.dumps(calc["input"], ensure_ascii=False), json.dumps(calc["result"], ensure_ascii=False), calc["formula"], calc["formula_version"], json.dumps(calc["sources"], ensure_ascii=False), calc["status"], calc["review_status"]])
        check_sheet = workbook.create_sheet("核查清单")
        check_sheet.append(["级别", "问题"])
        for level, text in self.quality_checks("plan_table", project["id"]):
            check_sheet.append([level, text])
        source_sheet = workbook.create_sheet("资料与证据")
        source_sheet.append(["资料名称", "类别", "SHA-256", "状态", "公开来源"])
        for doc in self.db.all("SELECT * FROM documents WHERE project_id = ?", (project["id"],)):
            source_sheet.append([doc["name"], doc["category"], doc["sha256"], doc["status"], doc["source_url"]])
        for sheet in workbook.worksheets:
            sheet.freeze_panes = "A2"
            sheet.sheet_view.showGridLines = False
            for column in range(1, sheet.max_column + 1):
                width = min(45, max(12, max(len(str(sheet.cell(row, column).value or "")) for row in range(1, sheet.max_row + 1)) * 1.6))
                sheet.column_dimensions[get_column_letter(column)].width = width
            for row in sheet.iter_rows():
                for cell in row:
                    cell.alignment = Alignment(vertical="top", wrap_text=True)
                    cell.font = Font(name=self._font_name(), size=10)
            for cell in sheet[1]:
                cell.fill = PatternFill("solid", fgColor="174A5B")
                cell.font = Font(name=self._font_name(), size=12, bold=True, color="FFFFFF")
        workbook.save(path)

    def _monitoring(self, project: dict[str, Any], path: Path) -> None:
        doc = self._document(project, "水土保持监测成果")
        doc.add_heading("1 项目与监测资料基础", level=1)
        self._table(doc, ["字段", "内容", "字段", "内容"], self._base_rows(project))
        records = self.monitoring_records(project["id"])
        doc.add_heading("2 实际监测记录", level=1)
        if not records:
            doc.add_paragraph("未录入实际监测记录。本工作稿不包含监测频次完成评价、扰动变化结论或水土流失防治效果结论。")
        else:
            self._table(
                doc, ["日期", "位置", "人员", "扰动面积(hm²)", "现场情况", "措施", "问题与整改", "确认"],
                [[r["monitored_at"], r["location"], r["personnel"], display(r["disturbed_area"]), r["condition_text"], r["measures_text"], r["issues_text"] + "；" + r["rectification_text"], "已确认" if r["confirmed"] else "待确认"] for r in records],
            )
        doc.add_heading("3 数据连续性与证据检查", level=1)
        doc.add_paragraph(f"共录入{len(records)}条记录；软件仅对已录入记录进行完整性检查，不推断未开展的监测工作。照片路径、坐标及原始记录应随成果一并归档。")
        self._add_common_checks(doc, "monitoring", project["id"])
        doc.save(path)

    def _acceptance(self, project: dict[str, Any], path: Path) -> None:
        doc = self._document(project, "水土保持设施验收成果")
        doc.add_heading("1 项目及验收资料", level=1)
        self._table(doc, ["字段", "内容", "字段", "内容"], self._base_rows(project))
        records = self.acceptance_records(project["id"])
        doc.add_heading("2 设计与实际对比", level=1)
        if not records:
            doc.add_paragraph("未录入措施核查记录。本工作稿不得作为设施已完成、指标已达标或验收通过的证明。")
        else:
            rows = []
            for record in records:
                design = record["design_quantity"]
                actual = record["actual_quantity"]
                rate = "无法计算" if not design or actual is None else f"{actual / design * 100:.2f}%"
                rows.append([record["measure_name"], record["category"], display(design), display(actual), record["unit"], rate, record["status"], record["issue"]])
            self._table(doc, ["措施", "类别", "设计量", "实际量", "单位", "完成率", "状态", "问题"], rows)
        doc.add_heading("3 核查结论边界", level=1)
        doc.add_paragraph("只有具备实际完成证据且经复核的记录才能作为验收判断依据。设计变更、整改、防治指标及依法需要的签字签章须另行核实。")
        self._add_common_checks(doc, "acceptance", project["id"])
        doc.save(path)

    def add_monitoring(self, project_id: str, data: dict[str, Any]) -> str:
        required = ("monitored_at", "location", "personnel", "condition_text")
        if any(not str(data.get(key, "")).strip() for key in required):
            raise ValueError("监测日期、位置、人员和现场情况均为必填")
        return self.db.insert("monitoring_records", {**data, "project_id": project_id, "created_at": utc_now()})

    def monitoring_records(self, project_id: str) -> list[dict[str, Any]]:
        return self.db.all("SELECT * FROM monitoring_records WHERE project_id = ? ORDER BY monitored_at", (project_id,))

    def add_acceptance(self, project_id: str, data: dict[str, Any]) -> str:
        if not str(data.get("measure_name", "")).strip():
            raise ValueError("措施名称不能为空")
        if not str(data.get("actual_source", "")).strip():
            raise ValueError("实际完成量必须记录来源")
        return self.db.insert("acceptance_records", {**data, "project_id": project_id, "created_at": utc_now()})

    def acceptance_records(self, project_id: str) -> list[dict[str, Any]]:
        return self.db.all("SELECT * FROM acceptance_records WHERE project_id = ? ORDER BY created_at", (project_id,))

    def deliverables(self, project_id: str) -> list[dict[str, Any]]:
        return self.db.all("SELECT * FROM deliverables WHERE project_id = ? ORDER BY created_at DESC", (project_id,))
