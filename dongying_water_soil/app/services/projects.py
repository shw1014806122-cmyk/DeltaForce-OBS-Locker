from __future__ import annotations

from datetime import datetime
from typing import Any

from app.database import Database, new_id, utc_now

PROJECT_FIELDS = {
    "name", "client", "location", "region", "longitude", "latitude",
    "project_type", "nature", "scale", "content", "start_date", "end_date",
    "contact", "source", "status", "deliverable_type", "manager", "reviewer",
    "notes", "land_area", "earthwork_volume", "source_url",
}

UNIT_FIELDS = {
    "name", "unit_type", "data_stage", "total_area", "permanent_area",
    "temporary_area", "disturbed_area", "land_type", "excavation", "fill",
    "borrow", "discard", "transfer_in", "transfer_out", "topsoil_strip",
    "topsoil_reuse", "source_note", "confirmed",
}

BUSINESS_FIELDS = {
    "contract_amount", "quoted_amount", "service_scope", "deadline",
    "external_review_cost", "ai_cost", "revision_count", "settlement_amount",
    "invoice_status", "received_amount", "notes",
}


class ProjectService:
    DELIVERY_STATUSES = {"已交付", "已归档", "已结算"}

    def __init__(self, db: Database):
        self.db = db

    def _require_delivery_gate(self, project: dict[str, Any]) -> None:
        gate = self.db.one(
            "SELECT g.*, d.path AS deliverable_path FROM quality_gates g "
            "JOIN deliverables d ON d.id = g.deliverable_id "
            "WHERE g.project_id = ? AND g.status = '通过' "
            "ORDER BY g.created_at DESC, g.rowid DESC LIMIT 1",
            (project["id"],),
        )
        if not gate:
            raise ValueError("没有质量门通过记录，不能进入交付、归档或结算状态")
        if gate["project_version"] != project["version"]:
            raise ValueError("项目数据在质量门通过后已变化，须重新执行质量门")
        from app.services.reports import ReportService
        if gate["source_fingerprint"] != ReportService(self.db).source_fingerprint(project["id"]):
            raise ValueError("质量门后的资料、计算、监测或审核状态已变化，须重新生成成果并执行质量门")
        from pathlib import Path
        from app.services.documents import DocumentService
        path = Path(gate["deliverable_path"])
        if not path.is_file() or DocumentService.sha256(path) != gate["deliverable_sha256"]:
            raise ValueError("质量门对应的成果文件已缺失或变化，须重新执行质量门")

    def create(self, data: dict[str, Any]) -> str:
        name = str(data.get("name", "")).strip()
        if not name:
            raise ValueError("项目名称不能为空")
        if data.get("status") in self.DELIVERY_STATUSES:
            raise ValueError("新项目不能直接进入交付、归档或结算状态")
        now = utc_now()
        year = datetime.now().year
        count = self.db.one(
            "SELECT COUNT(*) AS count FROM projects WHERE code LIKE ?", (f"DY-{year}-%",)
        )["count"]
        code = f"DY-{year}-{count + 1:04d}"
        while self.db.one("SELECT id FROM projects WHERE code = ?", (code,)):
            code = f"DY-{year}-{new_id()[:6].upper()}"
        record = {key: data[key] for key in PROJECT_FIELDS if key in data}
        record.update({
            "id": new_id(), "code": code, "name": name, "created_at": now,
            "updated_at": now, "is_sample": 0,
        })
        self.db.insert("projects", record)
        self.db.insert("businesses", {"project_id": record["id"]})
        self.db.insert(
            "tasks",
            {
                "project_id": record["id"],
                "title": "完善项目事实并上传原始资料",
                "detail": "先确认建设单位、位置、工程组成、占地和土石方，再运行项目诊断。",
                "priority": "高",
                "created_at": now,
            },
        )
        snapshot = self.db.get("projects", record["id"])
        self.db.snapshot(record["id"], "project", record["id"], snapshot or record, "创建项目")
        self.db.log("创建项目", f"{code} {name}", record["id"])
        return record["id"]

    def update(self, project_id: str, data: dict[str, Any]) -> None:
        previous = self.require(project_id)
        record = {key: data[key] for key in PROJECT_FIELDS if key in data}
        if "name" in record and not str(record["name"]).strip():
            raise ValueError("项目名称不能为空")
        new_status = record.get("status")
        content_changed = any(
            key != "status" and record[key] != previous[key] for key in record
        )
        if (
            previous["status"] in self.DELIVERY_STATUSES and content_changed
            and (new_status is None or new_status in self.DELIVERY_STATUSES)
        ):
            raise ValueError("已交付项目不能直接修改事实数据；请先转为整改状态并重新执行质量门")
        if new_status in self.DELIVERY_STATUSES and previous["status"] not in self.DELIVERY_STATUSES:
            if content_changed:
                raise ValueError("请先保存项目变更，再针对最新数据执行质量门后交付")
            self._require_delivery_gate(previous)
        record["updated_at"] = utc_now()
        record["version"] = int(previous["version"]) + 1
        self.db.update("projects", project_id, record)
        self.db.snapshot(project_id, "project", project_id, previous, "修改前自动留版")
        self.db.log("修改项目", f"版本 {previous['version']} → {record['version']}", project_id)

    def require(self, project_id: str) -> dict[str, Any]:
        project = self.db.get("projects", project_id)
        if not project:
            raise ValueError("项目不存在或已移除")
        return project

    def list(self, keyword: str = "") -> list[dict[str, Any]]:
        like = f"%{keyword.strip()}%"
        return self.db.all(
            "SELECT * FROM projects WHERE name LIKE ? OR code LIKE ? OR client LIKE ? "
            "ORDER BY is_sample ASC, updated_at DESC",
            (like, like, like),
        )

    def set_status(self, project_id: str, status: str) -> None:
        self.update(project_id, {"status": status})

    def add_unit(self, project_id: str, data: dict[str, Any]) -> str:
        self.require(project_id)
        if not str(data.get("name", "")).strip():
            raise ValueError("工程单元名称不能为空")
        record = {key: data[key] for key in UNIT_FIELDS if key in data}
        record.update({"project_id": project_id, "created_at": utc_now()})
        unit_id = self.db.insert("engineering_units", record)
        self.db.log("新增工程单元", str(data["name"]), project_id)
        return unit_id

    def update_unit(self, project_id: str, unit_id: str, data: dict[str, Any]) -> None:
        previous = self.db.get("engineering_units", unit_id)
        if not previous or previous["project_id"] != project_id:
            raise ValueError("工程单元不存在")
        record = {key: data[key] for key in UNIT_FIELDS if key in data}
        self.db.update("engineering_units", unit_id, record)
        self.db.snapshot(project_id, "engineering_unit", unit_id, previous, "工程单元修改前")
        self.db.log("修改工程单元", previous["name"], project_id)

    def remove_unit(self, project_id: str, unit_id: str) -> None:
        previous = self.db.get("engineering_units", unit_id)
        if not previous or previous["project_id"] != project_id:
            raise ValueError("工程单元不存在")
        self.db.snapshot(project_id, "engineering_unit", unit_id, previous, "移除前留版")
        self.db.execute("DELETE FROM engineering_units WHERE id = ?", (unit_id,))
        self.db.log("移除工程单元", previous["name"], project_id)

    def units(self, project_id: str) -> list[dict[str, Any]]:
        return self.db.all(
            "SELECT * FROM engineering_units WHERE project_id = ? ORDER BY created_at", (project_id,)
        )

    def update_business(self, project_id: str, data: dict[str, Any]) -> None:
        self.require(project_id)
        previous = self.db.get("businesses", project_id, "project_id") or {}
        record = {key: data[key] for key in BUSINESS_FIELDS if key in data}
        self.db.update("businesses", project_id, record, "project_id")
        self.db.snapshot(project_id, "business", project_id, previous, "经营数据修改前")

    def business(self, project_id: str) -> dict[str, Any]:
        return self.db.get("businesses", project_id, "project_id") or {}

    def add_task(self, project_id: str | None, title: str, detail: str = "", priority: str = "普通") -> str:
        return self.db.insert(
            "tasks",
            {
                "project_id": project_id, "title": title, "detail": detail,
                "priority": priority, "created_at": utc_now(),
            },
        )

    def complete_task(self, task_id: str) -> None:
        self.db.update("tasks", task_id, {"status": "已完成", "completed_at": utc_now()})

    def dashboard(self) -> dict[str, Any]:
        counts = {row["status"]: row["count"] for row in self.db.all(
            "SELECT status, COUNT(*) AS count FROM projects WHERE is_sample = 0 GROUP BY status"
        )}
        return {
            "total": self.db.one("SELECT COUNT(*) AS n FROM projects WHERE is_sample = 0")["n"],
            "active": sum(counts.get(s, 0) for s in ("资料收集中", "待补充资料", "诊断中", "编制中", "整改中")),
            "review": sum(counts.get(s, 0) for s in ("待 AI 审核", "待复审", "待专业人员审核", "待人工确认")),
            "delivered": counts.get("已交付", 0) + counts.get("已归档", 0) + counts.get("已结算", 0),
            "tasks": self.db.all(
                "SELECT t.*, p.name AS project_name FROM tasks t LEFT JOIN projects p ON p.id = t.project_id "
                "WHERE t.status = '待办' ORDER BY CASE t.priority WHEN '高' THEN 0 ELSE 1 END, t.created_at DESC LIMIT 8"
            ),
            "recent": self.db.all("SELECT * FROM projects ORDER BY updated_at DESC LIMIT 6"),
        }
