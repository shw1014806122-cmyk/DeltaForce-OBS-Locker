from __future__ import annotations

import json
import zipfile
from pathlib import Path

from app.database import Database, utc_now


class ArchiveService:
    def __init__(self, db: Database):
        self.db = db

    def export_package(self, project_id: str, destination: str | Path, include_originals: bool = True) -> Path:
        project = self.db.get("projects", project_id)
        if not project:
            raise ValueError("项目不存在")
        target = Path(destination)
        if target.suffix.lower() != ".zip":
            target = target.with_suffix(".zip")
        deliverables = self.db.all("SELECT * FROM deliverables WHERE project_id = ? ORDER BY created_at DESC", (project_id,))
        documents = self.db.all("SELECT * FROM documents WHERE project_id = ? ORDER BY uploaded_at", (project_id,))
        manifest = {
            "format": "DYSWC-REVIEW-PACKAGE-1",
            "created_at": utc_now(),
            "notice": "供专业审核与归档使用；AI或离线规则结果不替代依法要求的签字签章。",
            "project": project,
            "business_excluded": True,
            "engineering_units": self.db.all("SELECT * FROM engineering_units WHERE project_id = ?", (project_id,)),
            "calculations": self.db.all("SELECT * FROM calculation_records WHERE project_id = ?", (project_id,)),
            "review_findings": self.db.all("SELECT * FROM review_findings WHERE project_id = ?", (project_id,)),
            "ai_review_runs": self.db.all("SELECT * FROM ai_review_runs WHERE project_id = ?", (project_id,)),
            "ai_review_opinions": self.db.all("SELECT * FROM ai_review_opinions WHERE project_id = ?", (project_id,)),
            "ai_review_dispositions": self.db.all(
                "SELECT d.* FROM ai_review_dispositions d JOIN ai_review_opinions o ON o.id = d.opinion_id "
                "WHERE o.project_id = ? ORDER BY d.created_at", (project_id,),
            ),
            "external_reviews": self.db.all("SELECT * FROM external_reviews WHERE project_id = ?", (project_id,)),
            "quality_gates": self.db.all("SELECT * FROM quality_gates WHERE project_id = ?", (project_id,)),
            "document_manifest": [
                {key: value for key, value in row.items() if key not in {"recognition_text", "original_path", "stored_path"}}
                for row in documents
            ],
            "deliverable_manifest": [
                {key: value for key, value in row.items() if key != "path"} for row in deliverables
            ],
        }
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("项目档案.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            for item in deliverables:
                path = Path(item["path"])
                if path.is_file():
                    archive.write(path, f"成果版本/{path.name}")
            if include_originals:
                for item in documents:
                    path = Path(item["stored_path"])
                    if path.is_file():
                        archive.write(path, f"原始资料/{item['category']}/{item['name']}")
        self.db.log("导出专业审核资料包", target.name, project_id)
        return target
