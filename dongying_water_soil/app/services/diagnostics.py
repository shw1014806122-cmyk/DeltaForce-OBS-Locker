from __future__ import annotations

import json
from typing import Any

from app.constants import DOCUMENT_CATEGORIES
from app.database import Database, utc_now

BASE_REQUIRED = ["项目立项资料", "初步设计资料", "用地资料", "工程占地资料", "土石方资料", "施工组织资料", "现场照片"]
TYPE_DOCUMENTS = {
    "油田管线工程": ["总平面布置图", "施工图", "地质资料"],
    "集输工程": ["总平面布置图", "施工图", "地质资料"],
    "油田道路工程": ["总平面布置图", "施工图", "地形图"],
    "油田站场工程": ["总平面布置图", "施工图", "地质资料"],
    "多种工程组合项目": ["总平面布置图", "施工图", "地形图", "地质资料"],
}


class DiagnosisService:
    def __init__(self, db: Database):
        self.db = db

    @staticmethod
    def classify(area_hm2: float | None, earthwork_m3: float | None) -> dict[str, str]:
        if area_hm2 is not None and area_hm2 < 0 or earthwork_m3 is not None and earthwork_m3 < 0:
            raise ValueError("占地与土石方不能为负数")
        if (area_hm2 is not None and area_hm2 >= 5) or (earthwork_m3 is not None and earthwork_m3 >= 50000):
            return {
                "type": "水土保持方案报告书（预判）",
                "basis": "水利部令第53号第七条：征占地面积5公顷以上或者挖填土石方总量5万立方米以上。",
                "confidence": "满足规模条件，仍须人工确认区域与行政适用要求",
            }
        both_low = (
            area_hm2 is not None and area_hm2 < 0.5
            and earthwork_m3 is not None and earthwork_m3 < 1000
        )
        if both_low:
            return {
                "type": "无需编报水土保持方案（预判）",
                "basis": "水利部令第53号第七条：征占地面积不足0.5公顷并且挖填土石方总量不足1000立方米。",
                "confidence": "不免除水土流失防治责任，须人工确认",
            }
        table_trigger = (
            area_hm2 is not None and 0.5 <= area_hm2 < 5
        ) or (
            earthwork_m3 is not None and 1000 <= earthwork_m3 < 50000
        )
        if table_trigger and area_hm2 is not None and earthwork_m3 is not None:
            return {
                "type": "水土保持方案报告表（预判）",
                "basis": "水利部令第53号第七条：达到报告表规模区间且未达到报告书规模条件。",
                "confidence": "两项规模数据均已提供，仍须人工确认",
            }
        if table_trigger:
            missing = "挖填土石方总量" if earthwork_m3 is None else "征占地面积"
            return {
                "type": "报告书或报告表待判定",
                "basis": f"已披露指标达到报告表区间，但{missing}缺失，不能排除报告书条件。",
                "confidence": "资料不足",
            }
        return {
            "type": "待补充规模数据后判定",
            "basis": "征占地面积和挖填土石方总量需共同用于排除不同成果类型。",
            "confidence": "资料不足",
        }

    def required_documents(self, project_type: str) -> list[str]:
        required = list(BASE_REQUIRED)
        for key, categories in TYPE_DOCUMENTS.items():
            if key in project_type or project_type in key:
                required.extend(categories)
        return list(dict.fromkeys(required))

    def run(self, project_id: str, save: bool = True) -> dict[str, Any]:
        project = self.db.get("projects", project_id)
        if not project:
            raise ValueError("项目不存在")
        documents = self.db.all("SELECT * FROM documents WHERE project_id = ?", (project_id,))
        units = self.db.all("SELECT * FROM engineering_units WHERE project_id = ?", (project_id,))
        calculations = self.db.all("SELECT * FROM calculation_records WHERE project_id = ?", (project_id,))
        available = {row["category"] for row in documents if row["status"] != "识别失败"}
        required = self.required_documents(project["project_type"])
        missing_documents = [name for name in required if name not in available]
        missing_facts = []
        for field, label in (
            ("client", "建设单位"), ("location", "建设地点"), ("content", "建设内容"),
            ("land_area", "征占地面积"), ("earthwork_volume", "挖填土石方总量"),
            ("start_date", "计划开工时间"), ("end_date", "计划完工时间"),
        ):
            if project[field] is None or str(project[field]).strip() == "":
                missing_facts.append(label)
        warnings: list[str] = []
        for unit in units:
            total = unit["total_area"]
            permanent = unit["permanent_area"]
            temporary = unit["temporary_area"]
            if total is not None and permanent is not None and temporary is not None:
                if abs(total - permanent - temporary) > 0.0001:
                    warnings.append(f"工程单元“{unit['name']}”总占地与永久、临时占地之和不一致。")
            if unit["disturbed_area"] is not None and total is not None and unit["disturbed_area"] > total:
                warnings.append(f"工程单元“{unit['name']}”扰动面积大于总占地，请核查统计口径。")
            if not unit["source_note"]:
                warnings.append(f"工程单元“{unit['name']}”未记录数据来源。")
        if len(units) > 1:
            warnings.append("组合工程可能存在空间重叠；面积汇总前须用红线或GIS叠加核查，程序不会自动判为重复。")
        if not units:
            warnings.append("尚未建立工程单元，无法开展分区占地和土石方汇总。")
        unconfirmed = [unit["name"] for unit in units if not unit["confirmed"]]
        if unconfirmed:
            warnings.append("以下工程单元未经人工确认：" + "、".join(unconfirmed))
        failed_calcs = [row for row in calculations if row["status"] != "独立复核通过"]
        if failed_calcs:
            warnings.append(f"存在{len(failed_calcs)}条计算记录未通过独立复核，不得用于正式成果。")
        classification = self.classify(project["land_area"], project["earthwork_volume"])
        total_checks = len(required) + 7 + (1 if units else 0)
        passed_checks = len(required) - len(missing_documents) + 7 - len(missing_facts) + (1 if units else 0)
        completeness = round(max(0, passed_checks) / total_checks * 100) if total_checks else 0
        next_steps = []
        if missing_facts:
            next_steps.append("补充并确认项目事实：" + "、".join(missing_facts))
        if missing_documents:
            next_steps.append("按资料清单上传原始文件，识别失败或冲突资料不得标记为已确认。")
        if unconfirmed:
            next_steps.append("逐项核对工程单元的数据来源并人工确认。")
        if not next_steps:
            next_steps.append("进入专业计算中心，确保每项参数均记录来源并经过独立复核。")
        result = {
            "project_id": project_id,
            "classification": classification,
            "public_deliverable": project["deliverable_type"] if project["is_sample"] else "",
            "required_documents": required,
            "missing_documents": missing_documents,
            "missing_facts": missing_facts,
            "warnings": warnings,
            "completeness": completeness,
            "document_count": len(documents),
            "unit_count": len(units),
            "calculation_count": len(calculations),
            "next_steps": next_steps,
            "professional_confirmation": [
                "项目是否属于依法需要编报水土保持方案的区域与情形",
                "公示或既有成果形式是否与当前建设内容和规模一致",
                "工程占地、土石方与预测参数是否由有效原始资料支持",
            ],
            "generated_at": utc_now(),
            "rule_source": "https://www.gov.cn/gongbao/content/2023/content_5750628.htm",
        }
        if save:
            self.db.insert(
                "diagnoses",
                {"project_id": project_id, "result_json": json.dumps(result, ensure_ascii=False), "created_at": utc_now()},
            )
            if missing_facts or missing_documents:
                self.db.update("projects", project_id, {"status": "待补充资料", "updated_at": utc_now()})
            self.db.log("运行项目诊断", f"资料完整度 {completeness}%", project_id)
        return result

    def latest(self, project_id: str) -> dict[str, Any] | None:
        row = self.db.one(
            "SELECT result_json FROM diagnoses WHERE project_id = ? ORDER BY created_at DESC LIMIT 1",
            (project_id,),
        )
        return json.loads(row["result_json"]) if row else None
