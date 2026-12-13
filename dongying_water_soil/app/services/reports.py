from __future__ import annotations

import hashlib
import json
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.constants import CALCULATION_NAMES, DELIVERABLE_NAMES, EXTERNAL_REVIEW_STATEMENT
from app.database import Database, utc_now
from app.paths import ensure_data_layout
from app.services.diagnostics import DiagnosisService
from app.services.documents import DocumentService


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

    def _document(self, project: dict[str, Any], title: str, version: int) -> Document:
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
        name_paragraph = doc.add_paragraph()
        name_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        name_run = name_paragraph.add_run(project["name"])
        name_run.bold = True
        name_run.font.size = Pt(15)
        subtitle = doc.add_paragraph()
        subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
        subtitle.add_run(
            f"{project['code']}\nV{version} · 工作稿 · 本地规则生成 · 未经专业人员审核"
        ).italic = True
        doc.add_paragraph(
            "真实性声明：本文件仅引用项目档案中已录入的数据。未提供的信息统一标注“未提供”或“待补充”，"
            "不得据此推定工程事实、监测活动或验收结论。正式使用前须核对原始资料并完成必要专业审核。"
        )
        self._table(
            doc, ["成果版本", "项目数据版本", "生成时间", "当前状态"],
            [[f"V{version}", project["version"], utc_now(), "工作稿（不得直接报审或验收）"]],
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
            ["项目事实来源", "\n".join(filter(None, [project["source"], project["source_url"]])), "项目联系人", project["contact"]],
            ["项目负责人", project["manager"], "档案登记的审核人员", project["reviewer"]],
        ]

    def _evidence_documents(self, project_id: str) -> list[dict[str, Any]]:
        documents = self.db.all(
            "SELECT * FROM documents WHERE project_id = ? ORDER BY uploaded_at, id",
            (project_id,),
        )
        for index, document in enumerate(documents, start=1):
            document["evidence_id"] = f"E-{index:03d}"
        return documents

    def _knowledge_references(self, project: dict[str, Any]) -> list[dict[str, Any]]:
        return self.db.all(
            "SELECT * FROM knowledge_entries WHERE status = '有效' "
            "AND region IN ('全国', ?) ORDER BY category, id",
            (project["region"],),
        )

    @staticmethod
    def _knowledge_rows(entries: list[dict[str, Any]]) -> list[list[Any]]:
        return [
            [
                entry["category"], entry["title"], entry["number"], entry["issuer"],
                entry["effective_date"], entry["source_url"],
            ]
            for entry in entries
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

    def source_fingerprint(self, project_id: str) -> str:
        payload = {
            "project": self.db.get("projects", project_id),
            "documents": self.db.all(
                "SELECT id, name, category, sha256, status, source_url, uploaded_at "
                "FROM documents WHERE project_id = ? AND category != '外部专业审核' ORDER BY id",
                (project_id,),
            ),
            "engineering_units": self.db.all(
                "SELECT * FROM engineering_units WHERE project_id = ? ORDER BY id", (project_id,)
            ),
            "calculations": self.db.all(
                "SELECT * FROM calculation_records WHERE project_id = ? ORDER BY id", (project_id,)
            ),
            "monitoring": self.db.all(
                "SELECT * FROM monitoring_records WHERE project_id = ? ORDER BY id", (project_id,)
            ),
            "acceptance": self.db.all(
                "SELECT * FROM acceptance_records WHERE project_id = ? ORDER BY id", (project_id,)
            ),
            "review_findings": self.db.all(
                "SELECT * FROM review_findings WHERE project_id = ? ORDER BY id", (project_id,)
            ),
        }
        serialized = json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
        )
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def quality_checks(self, kind: str, project_id: str) -> list[tuple[str, str]]:
        project = self.db.get("projects", project_id)
        if not project:
            raise ValueError("项目不存在")
        docs = self.db.all("SELECT * FROM documents WHERE project_id = ?", (project_id,))
        content_docs = [row for row in docs if row["category"] != "外部专业审核"]
        units = self._units(project_id)
        calcs = self._calculations(project_id)
        checks: list[tuple[str, str]] = []
        if project["is_sample"]:
            checks.append(("重大", "公开资料示例只能用于熟悉流程，不得通过质量门或作为真实项目交付。"))
        if not project["content"]:
            checks.append(("重要", "建设内容未填写，工程分析缺少事实基础。"))
        if not content_docs:
            checks.append(("重要", "未上传原始项目资料，所有结论均需补证。"))
        if any(row["status"] != "已确认可用" for row in content_docs):
            checks.append(("重要", "存在尚未人工确认可用的原始项目资料。"))
        if not units or any(not row["confirmed"] for row in units):
            checks.append(("重要", "工程单元缺失或尚未全部人工确认。"))
        if any(row["status"] != "独立复核通过" for row in calcs):
            checks.append(("重大", "存在未通过独立复核的计算，不得引用为正式结果。"))
        if any(row["review_status"] != "人工已确认" for row in calcs):
            checks.append(("重要", "存在尚未人工确认的计算记录，须逐条核对参数、来源、公式与结果。"))
        open_findings = self.db.all(
            "SELECT level FROM review_findings WHERE project_id = ? AND status != '已整改' "
            "AND title != '规则预审未发现缺项'",
            (project_id,),
        )
        if open_findings:
            level = "重大" if any(row["level"] == "一级" for row in open_findings) else "重要"
            checks.append((level, f"仍有{len(open_findings)}项审核意见未记录整改或处置依据。"))
        elif not self.db.one(
            "SELECT id FROM activity_logs WHERE project_id = ? AND action = '离线规则预审'",
            (project_id,),
        ):
            checks.append(("重要", "尚未运行离线规则预审，不能证明已完成基础规则检查。"))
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
            if not any(
                row["module"] == "monitoring_summary" and row["review_status"] == "人工已确认"
                and row["status"] == "独立复核通过" for row in calcs
            ):
                checks.append(("重要", "缺少经独立复核且人工确认的监测汇总记录。"))
        elif kind == "acceptance":
            records = self.acceptance_records(project_id)
            if not records:
                checks.append(("重大", "没有措施核查记录，不得形成设施验收结论。"))
            if any(row["status"] != "已复核" for row in records):
                checks.append(("重要", "存在待核查或待整改的验收项目。"))
            if not any(
                row["module"] == "acceptance_summary" and row["review_status"] == "人工已确认"
                and row["status"] == "独立复核通过" for row in calcs
            ):
                checks.append(("重要", "缺少经独立复核且人工确认的验收数量核算记录。"))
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
            self._plan_book(project, path, version)
        elif kind == "plan_table":
            self._plan_table(project, path, version)
        elif kind == "monitoring":
            self._monitoring(project, path, version)
        else:
            self._acceptance(project, path, version)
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
            {
                "project": project, "kind": kind, "path": str(path),
                "quality_checks": self.quality_checks(kind, project_id),
                "source_fingerprint": self.source_fingerprint(project_id),
            },
            f"生成{title}",
        )
        self.db.log("生成成果工作稿", title, project_id)
        return self.db.get("deliverables", record_id)

    def _add_common_checks(self, doc: Document, kind: str, project_id: str) -> None:
        doc.add_heading("质量核查与责任边界", level=1)
        self._table(doc, ["级别", "检查事项"], [list(item) for item in self.quality_checks(kind, project_id)])
        doc.add_paragraph("本页检查结果由确定性规则产生，不等同于AI审核、外部专业人员签字或主管部门审查。")

    def _plan_book(self, project: dict[str, Any], path: Path, version: int) -> None:
        doc = self._document(project, "水土保持方案报告书", version)
        calculations = self._calculations(project["id"])
        doc.add_heading("1 综合说明", level=1)
        doc.add_paragraph("本章数据来自项目基本信息档案；未提供字段不作推断，建设地点与坐标不以区域名称反推。")
        self._table(doc, ["字段", "内容", "字段", "内容"], self._base_rows(project))
        diagnosis = DiagnosisService(self.db).classify(project["land_area"], project["earthwork_volume"])
        doc.add_paragraph(
            f"成果形式预判：{diagnosis['type']}；资料可信度：{diagnosis['confidence']}。"
            f"预判依据：{diagnosis['basis']} 最终成果形式须由专业人员结合有效规定和主管部门要求确认。"
        )

        doc.add_heading("2 项目概况与工程组成", level=1)
        doc.add_paragraph("建设内容：" + display(project["content"]))
        units = self._units(project["id"])
        self._table(
            doc,
            ["工程单元", "类型", "阶段", "总占地(hm²)", "永久(hm²)", "临时(hm²)", "扰动(hm²)", "来源", "确认"],
            [[
                unit["name"], unit["unit_type"], unit["data_stage"], display(unit["total_area"]),
                display(unit["permanent_area"]), display(unit["temporary_area"]),
                display(unit["disturbed_area"]), unit["source_note"],
                "已确认" if unit["confirmed"] else "待确认",
            ] for unit in units],
        )
        if not units:
            doc.add_paragraph("未建立工程单元，工程布置、占地分区与土石方流向待补充。")
        else:
            doc.add_heading("2.1 工程单元土石方记录", level=2)
            self._table(
                doc,
                ["工程单元", "挖方(m³)", "填方(m³)", "借方(m³)", "弃方(m³)", "调入(m³)", "调出(m³)", "表土剥离/回覆(m³)"],
                [[
                    unit["name"], display(unit["excavation"]), display(unit["fill"]),
                    display(unit["borrow"]), display(unit["discard"]), display(unit["transfer_in"]),
                    display(unit["transfer_out"]),
                    f"{display(unit['topsoil_strip'])} / {display(unit['topsoil_reuse'])}",
                ] for unit in units],
            )

        doc.add_heading("3 项目区自然条件与区域背景", level=1)
        doc.add_paragraph(
            "以下知识库条目仅作为背景检索线索，不直接成为项目自然条件、设计暴雨或侵蚀模数。"
            "正式报告须引用适用于项目位置的有效资料并完成现场调查核对。"
        )
        knowledge = self._knowledge_references(project)
        if knowledge:
            self._table(
                doc, ["类别", "题名", "文号/标准号", "发布单位", "实施日期", "检索来源"],
                self._knowledge_rows(knowledge),
            )
        else:
            doc.add_paragraph("未检索到已核验的区域背景或法规标准条目。")

        doc.add_heading("4 主体工程水土保持分析与评价", level=1)
        doc.add_paragraph(
            "工程选址、占地、土石方、施工组织和表土资源评价须由编制人员依据原始设计逐项完成。"
            "当前软件只提供档案与计算证据，不自动形成“无制约因素”或“符合要求”等评价结论。"
        )
        doc.add_heading("5 防治责任范围与防治分区", level=1)
        doc.add_paragraph(
            "项目档案总占地：" + display(project["land_area"], " hm²")
            + "；挖填土石方总量：" + display(project["earthwork_volume"], " m³")
            + "。责任范围和分区应以实际工程边界、扰动范围及有效设计为准，未确认单元不得直接作为定稿依据。"
        )
        doc.add_heading("6 水土流失分析与预测", level=1)
        erosion_count = sum(item["module"] == "erosion" for item in calculations)
        doc.add_paragraph(
            f"已保存{erosion_count}条水土流失预测计算记录，详见专业计算书。"
            "预测范围、时段、侵蚀模数和参数来源仍须逐项人工确认；没有记录时不形成定量预测结论。"
        )
        doc.add_heading("7 水土保持措施布设与工程量", level=1)
        measure_count = sum(item["module"] == "measure" for item in calculations)
        doc.add_paragraph(
            f"已保存{measure_count}条措施工程量计算记录。工程措施、植物措施和临时措施的位置、尺寸、"
            "工程量及设计图号必须来自真实设计；本程序不自动补设措施或推定其可实施性。"
        )
        doc.add_heading("8 水土保持监测要求", level=1)
        doc.add_paragraph(
            "监测范围、时段、内容、方法、点位和频次须按项目实际与有效依据编制。"
            "方案阶段的监测要求不等于已经开展监测；实际监测记录应在独立监测成果中归档。"
        )
        doc.add_heading("9 投资估算与效益分析", level=1)
        investment_count = sum(item["module"] == "investment" for item in calculations)
        indicator_count = sum(item["module"] == "indicator" for item in calculations)
        doc.add_paragraph(
            f"已保存{investment_count}条投资估算和{indicator_count}条防治指标计算记录。"
            "单价、费率、补偿标准和目标值均须有适用依据；效益与达标结论不得仅由软件状态替代专业判断。"
        )
        doc.add_heading("10 实施保障与结论待确认事项", level=1)
        doc.add_paragraph(
            "组织管理、后续设计、施工、监理、监测、验收及资金来源等安排待项目责任主体确认。"
            "本工作稿不自动给出方案可行、指标达标或行政许可结论。"
        )
        doc.add_heading("11 专业计算书", level=1)
        self._calculation_sections(doc, project["id"])
        doc.add_heading("12 资料来源与证据清单", level=1)
        self._source_sections(doc, project["id"])
        self._add_common_checks(doc, "plan_book", project["id"])
        doc.save(path)

    def _calculation_sections(
        self, doc: Document, project_id: str, modules: set[str] | None = None
    ) -> None:
        calculations = [
            item for item in self._calculations(project_id)
            if modules is None or item["module"] in modules
        ]
        if not calculations:
            doc.add_paragraph("尚无本章可引用的专业计算记录。")
            return
        doc.add_paragraph(
            "每条记录均保留输入、结果、来源和复核状态。“独立复核通过”仅表示同一软件的独立计算路径一致，"
            "仍须核对原始资料并完成人工确认；复核失败或待人工确认的记录不得作为正式结论依据。"
        )
        for calculation in calculations:
            title = CALCULATION_NAMES.get(calculation["module"], calculation["module"])
            doc.add_heading(f"{title}（记录 {calculation['id']}）", level=2)
            self._table(
                doc, ["追溯字段", "内容"],
                [
                    ["计算记录编号", calculation["id"]],
                    ["输入参数", json.dumps(calculation["input"], ensure_ascii=False, indent=2)],
                    ["计算结果", json.dumps(calculation["result"], ensure_ascii=False, indent=2)],
                    ["公式、单位与适用边界", calculation["formula"]],
                    ["公式版本", calculation["formula_version"]],
                    ["参数及记录来源", "\n".join(calculation["sources"])],
                    ["独立复核 / 人工确认", f"{calculation['status']} / {calculation['review_status']}"],
                    ["保存时间", calculation["created_at"]],
                ],
            )

    def _source_sections(self, doc: Document, project_id: str) -> None:
        documents = self._evidence_documents(project_id)
        if documents:
            self._table(
                doc,
                ["证据编号", "资料名称", "类别", "SHA-256", "状态", "上传时间", "公开来源"],
                [[
                    document["evidence_id"], document["name"], document["category"],
                    document["sha256"], document["status"], document["uploaded_at"],
                    document["source_url"],
                ] for document in documents],
            )
            doc.add_paragraph(
                "证据编号用于本成果内部回查；SHA-256用于核对归档文件是否变化，不证明文件内容真实、完整或适用于本项目。"
            )
        else:
            doc.add_paragraph("未上传原始资料，证据清单为空。")

    def _plan_table(self, project: dict[str, Any], path: Path, version: int) -> None:
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "方案表工作稿"
        sheet.append([f"水土保持方案报告表（V{version} 工作稿）"])
        sheet.merge_cells("A1:D1")
        sheet.append(["未经原始资料核验及专业人员审核，不得作为正式报审成果；未提供信息不得推定"])
        sheet.merge_cells("A2:D2")
        sheet.append(["成果版本", f"V{version}", "项目数据版本", project["version"]])
        sheet.append(["生成时间", utc_now(), "成果状态", "工作稿"])
        sheet.append(["字段", "内容", "字段", "内容"])
        for row in self._base_rows(project):
            sheet.append(row)
        sheet.append(["建设内容", project["content"] or "未提供"])
        sheet.merge_cells(start_row=sheet.max_row, start_column=2, end_row=sheet.max_row, end_column=4)
        diagnosis = DiagnosisService(self.db).classify(project["land_area"], project["earthwork_volume"])
        sheet.append(["成果类型预判", diagnosis["type"], "资料可信度", diagnosis["confidence"]])
        sheet.append(["判断依据", diagnosis["basis"]])
        sheet.merge_cells(start_row=sheet.max_row, start_column=2, end_row=sheet.max_row, end_column=4)
        sheet.append(["责任边界", "预判、规则检查和独立计算复核均不替代专业审核、签字签章或行政程序"])
        sheet.merge_cells(start_row=sheet.max_row, start_column=2, end_row=sheet.max_row, end_column=4)

        unit_sheet = workbook.create_sheet("工程单元")
        unit_sheet.append([
            "名称", "类型", "阶段", "总占地(hm²)", "永久(hm²)", "临时(hm²)", "扰动(hm²)",
            "挖方(m³)", "填方(m³)", "借方(m³)", "弃方(m³)", "来源", "确认状态",
        ])
        for unit in self._units(project["id"]):
            unit_sheet.append([
                unit["name"], unit["unit_type"], unit["data_stage"], unit["total_area"],
                unit["permanent_area"], unit["temporary_area"], unit["disturbed_area"],
                unit["excavation"], unit["fill"], unit["borrow"], unit["discard"],
                unit["source_note"], "已确认" if unit["confirmed"] else "待确认",
            ])

        calculations = self._calculations(project["id"])
        focus_sheet = workbook.create_sheet("指标与措施")
        focus_sheet.append(["计算记录编号", "类型", "输入", "结果", "来源", "独立复核", "人工确认"])
        for calculation in calculations:
            if calculation["module"] not in {"indicator", "measure"}:
                continue
            focus_sheet.append([
                calculation["id"], CALCULATION_NAMES.get(calculation["module"], calculation["module"]),
                json.dumps(calculation["input"], ensure_ascii=False),
                json.dumps(calculation["result"], ensure_ascii=False),
                json.dumps(calculation["sources"], ensure_ascii=False),
                calculation["status"], calculation["review_status"],
            ])

        calc_sheet = workbook.create_sheet("计算引用")
        calc_sheet.append(["计算记录编号", "模块", "输入", "结果", "公式与单位", "公式版本", "来源", "复核", "人工确认", "保存时间"])
        for calculation in calculations:
            calc_sheet.append([
                calculation["id"], CALCULATION_NAMES.get(calculation["module"], calculation["module"]),
                json.dumps(calculation["input"], ensure_ascii=False),
                json.dumps(calculation["result"], ensure_ascii=False), calculation["formula"],
                calculation["formula_version"], json.dumps(calculation["sources"], ensure_ascii=False),
                calculation["status"], calculation["review_status"], calculation["created_at"],
            ])
        check_sheet = workbook.create_sheet("核查清单")
        check_sheet.append(["级别", "问题"])
        for level, text in self.quality_checks("plan_table", project["id"]):
            check_sheet.append([level, text])
        source_sheet = workbook.create_sheet("资料与证据")
        source_sheet.append(["证据编号", "资料名称", "类别", "SHA-256", "状态", "上传时间", "公开来源"])
        for document in self._evidence_documents(project["id"]):
            source_sheet.append([
                document["evidence_id"], document["name"], document["category"], document["sha256"],
                document["status"], document["uploaded_at"], document["source_url"],
            ])
        knowledge_sheet = workbook.create_sheet("法规与标准检索")
        knowledge_sheet.append(["类别", "题名", "文号/标准号", "发布单位", "实施日期", "检索来源", "使用限制"])
        for row in self._knowledge_rows(self._knowledge_references(project)):
            knowledge_sheet.append([*row, "仅为检索线索，具体适用性和条文须核对有效原文"])

        for current_sheet in workbook.worksheets:
            current_sheet.freeze_panes = "A6" if current_sheet.title == "方案表工作稿" else "A2"
            current_sheet.sheet_view.showGridLines = False
            for column in range(1, current_sheet.max_column + 1):
                width = min(45, max(12, max(
                    len(str(current_sheet.cell(row, column).value or ""))
                    for row in range(1, current_sheet.max_row + 1)
                ) * 1.6))
                current_sheet.column_dimensions[get_column_letter(column)].width = width
            for row in current_sheet.iter_rows():
                for cell in row:
                    cell.alignment = Alignment(vertical="top", wrap_text=True)
                    cell.font = Font(name=self._font_name(), size=10)
            for cell in current_sheet[1]:
                cell.fill = PatternFill("solid", fgColor="174A5B")
                cell.font = Font(name=self._font_name(), size=12, bold=True, color="FFFFFF")
        workbook.save(path)

    def _monitoring(self, project: dict[str, Any], path: Path, version: int) -> None:
        doc = self._document(project, "水土保持监测成果", version)
        doc.add_heading("1 项目与监测资料基础", level=1)
        self._table(doc, ["字段", "内容", "字段", "内容"], self._base_rows(project))
        doc.add_paragraph(
            "监测任务、方案及批复依据须从项目原始资料中核实。本模板不以方案阶段的监测要求代替实际监测事实。"
        )
        records = self.monitoring_records(project["id"])
        documents = self._evidence_documents(project["id"])
        photo_evidence = {document["stored_path"]: document["evidence_id"] for document in documents}
        doc.add_heading("2 实际监测记录与原始来源", level=1)
        if not records:
            doc.add_paragraph("未录入实际监测记录。本工作稿不包含监测频次完成评价、扰动变化结论或水土流失防治效果结论。")
        else:
            self._table(
                doc,
                ["记录编号", "日期", "位置", "人员", "扰动面积(hm²)", "现场情况", "措施", "原始记录来源", "确认"],
                [[
                    f"M-{index:03d}", record["monitored_at"], record["location"], record["personnel"],
                    display(record["disturbed_area"]), record["condition_text"], record["measures_text"],
                    record["source_note"], "已确认" if record["confirmed"] else "待确认",
                ] for index, record in enumerate(records, start=1)],
            )
            doc.add_heading("2.1 坐标与照片证据", level=2)
            self._table(
                doc,
                ["记录编号", "经度", "纬度", "照片路径", "照片证据编号", "坐标/证据说明"],
                [[
                    f"M-{index:03d}", display(record["longitude"]), display(record["latitude"]),
                    record["photo_path"], photo_evidence.get(record["photo_path"], "未关联归档证据"),
                    "坐标和照片仅按录入内容列示，须核对坐标系、拍摄时间和原始文件",
                ] for index, record in enumerate(records, start=1)],
            )

        doc.add_heading("3 已确认监测记录汇总计算", level=1)
        self._calculation_sections(doc, project["id"], {"monitoring_summary"})
        doc.add_heading("4 防治指标与措施计算引用", level=1)
        self._calculation_sections(doc, project["id"], {"indicator", "measure"})
        doc.add_heading("5 问题与整改记录", level=1)
        issue_rows = [[
            f"M-{index:03d}", record["monitored_at"], record["location"],
            record["issues_text"], record["rectification_text"],
        ] for index, record in enumerate(records, start=1) if record["issues_text"] or record["rectification_text"]]
        if issue_rows:
            self._table(doc, ["记录编号", "日期", "位置", "发现问题", "整改情况记录"], issue_rows)
            doc.add_paragraph("整改文字记录不等于整改复核完成；须另行核验整改后证据、复核人员和复核时间。")
        else:
            doc.add_paragraph("未录入问题或整改信息；这不代表现场无问题。")
        doc.add_heading("6 数据连续性与证据检查", level=1)
        doc.add_paragraph(
            f"共录入{len(records)}条记录，其中已确认{sum(bool(record['confirmed']) for record in records)}条。"
            "软件仅对已录入记录进行完整性和确定性汇总，不推断未开展的监测工作，也不补写缺失时段。"
            "照片、坐标、原始记录表和必要的监测季报/总结应随成果一并归档。"
        )
        doc.add_heading("7 资料来源与证据清单", level=1)
        self._source_sections(doc, project["id"])
        self._add_common_checks(doc, "monitoring", project["id"])
        doc.save(path)

    def _acceptance(self, project: dict[str, Any], path: Path, version: int) -> None:
        doc = self._document(project, "水土保持设施验收成果", version)
        doc.add_heading("1 项目及验收资料", level=1)
        self._table(doc, ["字段", "内容", "字段", "内容"], self._base_rows(project))
        doc.add_heading("2 验收依据、范围与责任边界", level=1)
        doc.add_paragraph(
            "方案及批复、后续设计、设计变更、施工与监理、监测、竣工图和现场核查资料须逐项归档。"
            "本模板不填写未提供的验收时间、验收组织、参加单位或签字人员，不替代依法开展的验收程序。"
        )
        records = self.acceptance_records(project["id"])
        doc.add_heading("3 设计与实际对比及逐项证据", level=1)
        if not records:
            doc.add_paragraph("未录入措施核查记录。本工作稿不得作为设施已完成、指标已达标或验收通过的证明。")
        else:
            self._table(
                doc,
                ["核查编号", "措施", "类别", "设计量", "实际量", "单位", "完成率", "状态", "设计来源", "实际来源"],
                [[
                    f"A-{index:03d}", record["measure_name"], record["category"],
                    display(record["design_quantity"]), display(record["actual_quantity"]), record["unit"],
                    "不计算" if not record["design_quantity"] or record["actual_quantity"] is None
                    else f"{record['actual_quantity'] / record['design_quantity'] * 100:.2f}%",
                    record["status"], record["design_source"], record["actual_source"],
                ] for index, record in enumerate(records, start=1)],
            )
            doc.add_paragraph(
                "单项完成率仅在实际量和非零设计量均存在时计算；实际量超过设计量时仍原样列示，须核查设计变更和计量口径。"
            )

        doc.add_heading("4 已复核措施数量分组核算", level=1)
        self._calculation_sections(doc, project["id"], {"acceptance_summary"})
        doc.add_heading("5 防治指标计算与确认状态", level=1)
        self._calculation_sections(doc, project["id"], {"indicator"})
        doc.add_heading("6 问题与整改跟踪", level=1)
        issue_rows = [[
            f"A-{index:03d}", record["measure_name"], record["issue"],
            record["rectification"], record["status"],
        ] for index, record in enumerate(records, start=1) if record["issue"] or record["rectification"]]
        if issue_rows:
            self._table(doc, ["核查编号", "措施或核查项", "问题", "整改记录", "当前核查状态"], issue_rows)
            doc.add_paragraph("整改完成、复核通过和验收结论属于不同状态，不得以填写整改文字替代复核证据。")
        else:
            doc.add_paragraph("未录入问题或整改信息；这不代表核查项目无问题或已具备验收条件。")
        doc.add_heading("7 核查结论边界", level=1)
        doc.add_paragraph(
            "只有具备实际完成证据且经复核的记录才能作为验收判断依据。设计变更、整改、防治指标及依法需要的"
            "签字签章须另行核实；本工作稿不自动生成验收合格结论或验收鉴定书。"
        )
        doc.add_heading("8 资料来源与证据清单", level=1)
        self._source_sections(doc, project["id"])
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

    def add_external_review(self, project_id: str, data: dict[str, Any]) -> str:
        required = (
            "deliverable_id", "document_id", "reviewer_name", "organization",
            "professional_title", "expertise", "reviewed_at", "review_scope",
            "conclusion", "opinion", "responsibility_statement",
        )
        labels = {
            "reviewer_name": "审核人员", "organization": "所在单位",
            "professional_title": "职称或专业身份", "expertise": "审核专业",
            "reviewed_at": "审核日期", "review_scope": "审核范围", "opinion": "审核意见",
        }
        for key in required:
            if not str(data.get(key, "")).strip():
                raise ValueError(f"{labels.get(key, key)}不能为空")
        deliverable = self.db.get("deliverables", str(data["deliverable_id"]).strip())
        if not deliverable or deliverable["project_id"] != project_id:
            raise ValueError("外部审核必须绑定当前项目的具体成果版本")
        document = self.db.get("documents", str(data["document_id"]).strip())
        if (
            not document or document["project_id"] != project_id
            or document["category"] != "外部专业审核"
        ):
            raise ValueError("签署审核文件必须归档为当前项目的外部专业审核资料")
        try:
            date.fromisoformat(str(data["reviewed_at"]).strip())
        except ValueError:
            raise ValueError("审核日期必须为 YYYY-MM-DD") from None
        if data["conclusion"] not in {"通过", "整改后复审", "不通过"}:
            raise ValueError("外部审核结论必须为通过、整改后复审或不通过")
        if str(data["responsibility_statement"]).strip() != EXTERNAL_REVIEW_STATEMENT:
            raise ValueError("审核人员须确认完整责任声明，不得由软件代签或省略")
        if not DocumentService(self.db).verify_original(document["id"]):
            raise ValueError("签署审核文件缺失或哈希不匹配，不能登记为有效审核凭证")
        keys = (
            "deliverable_id", "document_id", "reviewer_name", "organization",
            "professional_title", "expertise", "reviewed_at", "review_scope",
            "conclusion", "opinion", "responsibility_statement",
        )
        record = {key: str(data[key]).strip() for key in keys}
        record_id = self.db.insert(
            "external_reviews",
            {"project_id": project_id, **record, "created_at": utc_now()},
        )
        self.db.log(
            "登记外部专业审核",
            f"{record['reviewer_name']}｜{deliverable['title']}｜{record['conclusion']}",
            project_id,
        )
        return record_id

    def external_reviews(
        self, project_id: str, deliverable_id: str = ""
    ) -> list[dict[str, Any]]:
        condition = "AND r.deliverable_id = ?" if deliverable_id else ""
        params = (project_id, deliverable_id) if deliverable_id else (project_id,)
        return self.db.all(
            "SELECT r.*, d.title AS deliverable_title, d.kind AS deliverable_kind, "
            "d.version AS deliverable_version, f.name AS signed_file_name, "
            "f.sha256 AS signed_file_sha256, f.stored_path AS signed_file_path "
            "FROM external_reviews r "
            "JOIN deliverables d ON d.id = r.deliverable_id "
            "JOIN documents f ON f.id = r.document_id "
            f"WHERE r.project_id = ? {condition} ORDER BY r.created_at DESC, r.id",
            params,
        )

    def apply_quality_gate(
        self, deliverable_id: str, external_review_id: str, confirmed_by: str
    ) -> dict[str, Any]:
        deliverable = self.db.get("deliverables", deliverable_id)
        if not deliverable:
            raise ValueError("成果版本不存在")
        project = self.db.get("projects", deliverable["project_id"])
        confirmed_by = str(confirmed_by).strip()
        if not confirmed_by:
            raise ValueError("质量门操作人不能为空")
        checks = list(self.quality_checks(deliverable["kind"], deliverable["project_id"]))
        source_fingerprint = self.source_fingerprint(project["id"])
        generation = self.db.one(
            "SELECT snapshot_json FROM versions WHERE project_id = ? AND entity_type = 'deliverable' "
            "AND entity_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (project["id"], deliverable_id),
        )
        generated_fingerprint = (
            json.loads(generation["snapshot_json"]).get("source_fingerprint") if generation else None
        )
        if not generated_fingerprint or generated_fingerprint != source_fingerprint:
            checks.append((
                "重大", "项目事实、证据、计算或审核状态在成果生成后已变化，须重新生成工作稿并送外部审核。",
            ))
        review = self.db.get("external_reviews", str(external_review_id).strip())
        linked_review_id = None
        if not review:
            checks.append(("重大", "未选择有效的外部专业审核记录。"))
        elif review["project_id"] != project["id"] or review["deliverable_id"] != deliverable_id:
            checks.append(("重大", "外部审核记录与当前项目或成果版本不匹配。"))
        else:
            linked_review_id = review["id"]
            if review["conclusion"] != "通过":
                checks.append(("重大", f"外部专业审核结论为“{review['conclusion']}”，不能通过质量门。"))
            if not DocumentService(self.db).verify_original(review["document_id"]):
                checks.append(("重大", "外部审核签署文件缺失或已变化，凭证哈希核验失败。"))
            if date.fromisoformat(review["reviewed_at"]) < datetime.fromisoformat(
                deliverable["created_at"]
            ).date():
                checks.append(("重大", "外部审核日期早于成果版本生成日期，不能证明已审阅该版本。"))

        path = Path(deliverable["path"])
        if path.is_file():
            deliverable_sha256 = DocumentService.sha256(path)
        else:
            deliverable_sha256 = ""
            checks.append(("重大", "成果文件不存在，无法固定定稿版本。"))
        blockers = [text for level, text in checks if level in {"重大", "重要"}]
        status = "阻断" if blockers else "通过"
        gate_id = self.db.insert(
            "quality_gates",
            {
                "project_id": project["id"], "deliverable_id": deliverable_id,
                "external_review_id": linked_review_id, "status": status,
                "checks_json": json.dumps(checks, ensure_ascii=False),
                "deliverable_sha256": deliverable_sha256,
                "source_fingerprint": source_fingerprint,
                "project_version": project["version"], "confirmed_by": confirmed_by,
                "created_at": utc_now(),
            },
        )
        self.db.log(
            "执行成果质量门",
            f"{deliverable['title']}｜{status}｜阻断项{len(blockers)}",
            project["id"],
        )
        if blockers:
            raise ValueError("质量门已阻断并留存记录：\n- " + "\n- ".join(blockers))
        new_status = "质量门通过·待签章"
        self.db.update("deliverables", deliverable_id, {"status": new_status})
        self.db.snapshot(
            project["id"], "quality_gate", gate_id,
            {
                "deliverable": self.db.get("deliverables", deliverable_id),
                "external_review_id": linked_review_id, "checks": checks,
                "deliverable_sha256": deliverable_sha256, "confirmed_by": confirmed_by,
            },
            "质量门通过，固定成果版本与外部审核责任记录",
        )
        return self.db.get("quality_gates", gate_id)

    def deliverables(self, project_id: str) -> list[dict[str, Any]]:
        return self.db.all("SELECT * FROM deliverables WHERE project_id = ? ORDER BY created_at DESC", (project_id,))
