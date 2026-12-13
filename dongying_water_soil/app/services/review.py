from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, Any

from app.constants import EXPERTS
from app.database import Database, utc_now
from app.services.diagnostics import DiagnosisService

if TYPE_CHECKING:
    from app.services.models import ModelService


EXPERT_TASKS = {
    "水土保持专家": "核查防治责任范围、预测、措施体系、防治指标及监测验收之间的证据缺口和数据矛盾",
    "工程设计专家": "核查工程组成、占地、土石方、措施布置及不同工程单元之间的一致性",
    "水文水力专家": "核查水文水力计算的适用条件、单位、输入来源及排水措施衔接，不补造设计参数",
    "造价专家": "核查措施工程量、单价来源、费用汇总及工程量与投资之间的对应关系",
    "法规专家": "核查成果形式、法规标准引用、适用区域和效力状态；无法从输入核验时明确列为待人工确认",
    "资料真实性专家": "核查原始资料、来源、版本、签署和证据链缺口，不推断未提供的工程事实",
    "报告审核专家": "核查成果章节、表格、编号、前后表述和计算引用的一致性",
    "总审核专家": "汇总输入中已有的专业问题，识别跨专业矛盾和重大缺项，不得代替其他专业作出合规通过结论",
}


class ReviewService:
    """离线规则与在线AI辅助复核；二者均不冒充真实专家签署意见。"""

    def __init__(self, db: Database):
        self.db = db

    def _checks(self, project_id: str) -> list[dict[str, str]]:
        project = self.db.get("projects", project_id)
        if not project:
            raise ValueError("项目不存在")
        docs = self.db.all("SELECT * FROM documents WHERE project_id = ?", (project_id,))
        units = self.db.all("SELECT * FROM engineering_units WHERE project_id = ?", (project_id,))
        calculations = self.db.all("SELECT * FROM calculation_records WHERE project_id = ?", (project_id,))
        deliverables = self.db.all("SELECT * FROM deliverables WHERE project_id = ?", (project_id,))
        findings: list[dict[str, str]] = []

        def add(expert: str, level: str, title: str, detail: str, recommendation: str) -> None:
            findings.append({
                "expert": expert, "level": level, "title": title,
                "detail": detail, "recommendation": recommendation,
            })

        if not project["content"] or not project["location"]:
            add("工程设计专家", "二级", "工程事实不完整", "建设地点或建设内容未填写，无法核对工程布置与措施对应关系。", "依据立项、设计和现场资料补齐，并由用户确认。")
        if not units:
            add("工程设计专家", "二级", "未建立工程单元", "井场、道路、管线和临时场地未分别建立数据记录。", "按实际工程组成建立单元，避免重复统计。")
        for unit in units:
            if unit["total_area"] is not None and unit["permanent_area"] is not None and unit["temporary_area"] is not None:
                if abs(unit["total_area"] - unit["permanent_area"] - unit["temporary_area"]) > 0.0001:
                    add("工程设计专家", "一级", f"占地矛盾：{unit['name']}", "总占地不等于永久占地与临时占地之和。", "回查用地或测绘资料，保留冲突记录，不得直接覆盖原值。")
            if not unit["source_note"]:
                add("资料真实性专家", "二级", f"单元缺少来源：{unit['name']}", "该工程单元未记录设计、测绘或现场资料来源。", "补充来源说明或关联原始文件。")
        modules = {row["module"] for row in calculations}
        if "erosion" not in modules:
            add("水土保持专家", "二级", "缺少水土流失预测计算", "未发现独立计算程序保存的预测记录，不能由文字或AI替代。", "补充有来源的面积、侵蚀模数和预测时段后执行计算。")
        if any(row["status"] != "独立复核通过" for row in calculations):
            add("水土保持专家", "一级", "存在计算复核异常", "至少一条计算未通过独立复核。", "停止使用该结果，核对公式、单位与输入后重新计算。")
        if "measure" in modules and "investment" not in modules:
            add("造价专家", "二级", "措施工程量与投资未闭环", "已有工程量记录但未发现投资估算记录。", "录入有价格依据的单价并生成投资估算。")
        if not modules.intersection({"hydraulic_rational", "hydraulic_manning"}):
            add("水文水力专家", "三级", "排水水力适用性待核实", "当前未发现水力计算；仅在项目确有排水设施设计时需要补充。", "先核实排水设施及设计资料；适用时录入真实参数，不适用时记录理由。")
        try:
            classification = DiagnosisService(self.db).classify(project["land_area"], project["earthwork_volume"])
            if "预判）" not in classification["type"]:
                add("法规专家", "二级", "成果类型尚不能确定", classification["basis"], "补齐规模数据并结合区域及主管部门要求人工确认。")
        except ValueError as exc:
            add("法规专家", "一级", "规模数据不合法", str(exc), "核对原始资料后修正。")
        if not docs:
            add("资料真实性专家", "一级", "无原始项目资料", "项目档案中没有任何原始文件，无法建立证据链。", "上传合法取得的项目资料并核对本地识别结果。")
        elif any(row["status"] != "已确认可用" for row in docs):
            add("资料真实性专家", "二级", "资料尚未全部确认", "存在已上传但未确认为可用的资料。", "逐份核对文件内容、版本与识别结果。")
        if project["is_sample"]:
            add("资料真实性专家", "一级", "公开示例不可直接交付", "当前项目由公开公示初始化，缺失资料不能视为不存在。", "仅用于熟悉流程；真实生产应新建项目并导入合法原始资料。")
        if not deliverables:
            add("报告审核专家", "三级", "尚未生成成果工作稿", "没有可用于章节、表格和数据一致性检查的成果版本。", "在对应独立编制中心生成工作稿后复查。")
        major_count = sum(1 for item in findings if item["level"] == "一级")
        if major_count:
            add("总审核专家", "一级", "重大错误未解决", f"本轮规则预审发现{major_count}项其他专业重大错误。", "全部整改并复审前，不得标记为审核通过或正式交付。")
        elif findings:
            add("总审核专家", "四级", "整改后安排复审", f"本轮发现{len(findings)}项非重大规则问题。", "逐项记录整改依据，并保留外部专业人员最终确认。")
        else:
            add("总审核专家", "四级", "规则预审未发现缺项", "仅表示当前离线规则未触发问题，不代表AI或人工专家审核通过。", "按需开展在线AI复核及真实专业人员审核。")
        assert {item["expert"] for item in findings} <= set(EXPERTS)
        return findings

    def run(self, project_id: str, deliverable_type: str = "综合成果") -> list[dict[str, Any]]:
        checks = self._checks(project_id)
        for check in checks:
            existing_open = self.db.one(
                "SELECT id FROM review_findings WHERE project_id = ? AND expert = ? AND title = ? AND status != '已整改'",
                (project_id, check["expert"], check["title"]),
            )
            if existing_open:
                continue
            self.db.insert(
                "review_findings",
                {
                    **check, "project_id": project_id, "deliverable_type": deliverable_type,
                    "created_at": utc_now(),
                },
            )
        self.db.log("离线规则预审", f"触发{len(checks)}项检查", project_id)
        return self.findings(project_id)

    def findings(self, project_id: str, include_resolved: bool = True) -> list[dict[str, Any]]:
        condition = "" if include_resolved else "AND status != '已整改'"
        return self.db.all(
            f"SELECT * FROM review_findings WHERE project_id = ? {condition} "
            "ORDER BY CASE level WHEN '一级' THEN 1 WHEN '二级' THEN 2 WHEN '三级' THEN 3 ELSE 4 END, created_at DESC",
            (project_id,),
        )

    def resolve(self, finding_id: str, resolution: str) -> None:
        if not resolution.strip():
            raise ValueError("整改说明不能为空，并应写明资料、计算或人工确认依据")
        finding = self.db.get("review_findings", finding_id)
        if not finding:
            raise ValueError("审核问题不存在")
        self.db.update(
            "review_findings", finding_id,
            {"status": "已整改", "resolution": resolution.strip(), "resolved_at": utc_now()},
        )
        self.db.log("整改审核问题", finding["title"], finding["project_id"])

    def run_online(
        self,
        project_id: str,
        assignments: dict[str, str],
        model_service: ModelService,
        requested_by: str,
        deliverable_type: str = "综合成果",
    ) -> dict[str, Any]:
        operator = requested_by.strip()
        if not operator:
            raise ValueError("在线复核操作人不能为空")
        project = self.db.get("projects", project_id)
        if not project:
            raise ValueError("项目不存在")
        unknown = set(assignments) - set(EXPERTS)
        if unknown:
            raise ValueError("在线复核包含未知专业分工")
        selected = {expert: assignments.get(expert, "").strip() for expert in EXPERTS}
        selected = {expert: config_id for expert, config_id in selected.items() if config_id}
        if not selected:
            raise ValueError("至少为一个专业分配在线模型")
        configs = {}
        for expert, config_id in selected.items():
            config = self.db.get("model_configs", config_id)
            if not config:
                raise ValueError(f"{expert}分配的模型配置不存在")
            configs[expert] = config

        payload = {
            "notice": "仅作在线AI辅助复核，不是人工专家意见；未知事实必须标记为无法判断。",
            "project": {
                key: project[key] for key in (
                    "code", "name", "client", "location", "project_type", "content",
                    "land_area", "earthwork_volume", "version",
                )
            },
            "diagnosis": DiagnosisService(self.db).run(project_id, save=False),
            "open_rule_findings": [
                {key: row[key] for key in ("expert", "level", "title", "detail")}
                for row in self.findings(project_id, include_resolved=False)
            ],
        }
        input_json = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        input_sha256 = hashlib.sha256(input_json.encode("utf-8")).hexdigest()
        assignment_snapshot = {
            expert: {
                "config_id": config["id"], "provider": config["provider"],
                "model": config["model"], "task": EXPERT_TASKS[expert],
            }
            for expert, config in configs.items()
        }
        run_id = self.db.insert("ai_review_runs", {
            "project_id": project_id, "deliverable_type": deliverable_type,
            "requested_by": operator, "input_json": input_json, "input_sha256": input_sha256,
            "assignments_json": json.dumps(assignment_snapshot, ensure_ascii=False),
            "status": "执行中", "created_at": utc_now(),
        })
        opinion_ids: dict[str, str] = {}
        for expert, config in configs.items():
            opinion_ids[expert] = self.db.insert("ai_review_opinions", {
                "run_id": run_id, "project_id": project_id, "expert": expert,
                "task": EXPERT_TASKS[expert], "config_id": config["id"],
                "provider": config["provider"], "model": config["model"],
                "status": "待调用", "created_at": utc_now(),
            })

        succeeded = 0
        failed = 0
        for expert, config in configs.items():
            opinion_id = opinion_ids[expert]
            system_prompt = (
                f"你是在线AI复核助手，当前仅承担“{expert}”的辅助检查任务，不是真实专家。"
                f"任务分工：{EXPERT_TASKS[expert]}。"
                "只能依据输入指出问题、证据缺口和矛盾；不得补造工程事实、监测数据、坐标、尺寸、参数或法规条文，"
                "不得给出人工审核通过、合规通过或签章结论。按“发现问题 / 证据缺口 / 需人工确认”输出中文原始意见；"
                "没有依据时明确写无法判断。"
            )
            try:
                content = model_service.chat(config["id"], [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": input_json},
                ])
                if not content.strip():
                    raise ValueError("模型返回空内容")
                self.db.update("ai_review_opinions", opinion_id, {
                    "status": "已返回", "raw_opinion": content, "completed_at": utc_now(),
                })
                succeeded += 1
            except Exception as exc:
                self.db.update("ai_review_opinions", opinion_id, {
                    "status": "调用失败", "error": str(exc), "completed_at": utc_now(),
                })
                failed += 1
        status = "已完成" if not failed else ("全部失败" if not succeeded else "部分失败")
        self.db.update("ai_review_runs", run_id, {"status": status, "completed_at": utc_now()})
        self.db.log(
            "在线多模型辅助复核",
            f"{len(configs)}个专业分工；返回{succeeded}项，失败{failed}项；未记录密钥",
            project_id,
        )
        return {"run_id": run_id, "status": status, "succeeded": succeeded, "failed": failed}

    def online_opinions(self, project_id: str) -> list[dict[str, Any]]:
        return self.db.all(
            "SELECT * FROM ai_review_opinions WHERE project_id = ? ORDER BY created_at DESC, expert",
            (project_id,),
        )

    def dispose_online(
        self,
        opinion_id: str,
        decision: str,
        note: str,
        operator: str,
        title: str = "",
        level: str = "二级",
    ) -> str | None:
        opinion = self.db.get("ai_review_opinions", opinion_id)
        if not opinion:
            raise ValueError("在线AI意见不存在")
        if opinion["status"] != "已返回" or opinion["disposition"] != "待人工甄别":
            raise ValueError("仅可对尚未处置且已成功返回的在线AI意见登记一次处置")
        if decision not in {"采纳", "部分采纳", "驳回", "仅记录"}:
            raise ValueError("人工处置结论无效")
        note = note.strip()
        operator = operator.strip()
        if not note or not operator:
            raise ValueError("人工处置依据和处置人均不能为空")
        finding_id = None
        if decision in {"采纳", "部分采纳"}:
            if not title.strip():
                raise ValueError("采纳AI意见时必须填写整改线索标题")
            if level not in {"一级", "二级", "三级", "四级"}:
                raise ValueError("整改线索级别无效")
            run = self.db.get("ai_review_runs", opinion["run_id"])
            finding_id = self.db.insert("review_findings", {
                "project_id": opinion["project_id"], "deliverable_type": run["deliverable_type"],
                "expert": opinion["expert"], "level": level,
                "title": f"AI整改线索（人工{decision}）：{title.strip()}",
                "detail": (
                    f"以下来自{opinion['provider']} / {opinion['model']}的在线AI原始输出，"
                    f"由{operator}人工{decision}为整改线索，不是人工专家签署意见：\n{opinion['raw_opinion']}"
                ),
                "recommendation": note, "created_at": utc_now(),
            })
        created_at = utc_now()
        self.db.insert("ai_review_dispositions", {
            "opinion_id": opinion_id, "decision": decision, "note": note,
            "operator": operator, "finding_id": finding_id, "created_at": created_at,
        })
        self.db.update("ai_review_opinions", opinion_id, {
            "disposition": decision, "disposition_note": note,
            "disposition_by": operator, "disposition_at": created_at, "finding_id": finding_id,
        })
        self.db.log("人工处置在线AI意见", f"{opinion['expert']}：{decision}", opinion["project_id"])
        return finding_id

    def summary(self, project_id: str) -> dict[str, int]:
        rows = self.findings(project_id, include_resolved=False)
        return {
            "open": len(rows),
            "major": sum(1 for row in rows if row["level"] == "一级"),
            "resolved": len(self.db.all(
                "SELECT id FROM review_findings WHERE project_id = ? AND status = '已整改'", (project_id,)
            )),
        }
