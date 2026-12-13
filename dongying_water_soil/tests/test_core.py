from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from docx import Document
from openpyxl import load_workbook

from app.database import Database
from app.seed import seed_public_data
from app.services.archive import ArchiveService
from app.services.backup import BackupService
from app.services.diagnostics import DiagnosisService
from app.services.documents import DocumentService
from app.services.gis import GISService
from app.services.models import ModelService
from app.services.projects import ProjectService
from app.services.reports import ReportService
from app.services.review import ReviewService


@pytest.fixture()
def db(tmp_path: Path):
    database = Database(tmp_path / "test.db")
    yield database
    database.close()


def make_project(db: Database) -> str:
    service = ProjectService(db)
    return service.create({
        "name": "东营测试井场工程", "client": "测试建设单位", "location": "东营市河口区",
        "project_type": "油田井场工程", "content": "依据测试资料新建井场。",
        "land_area": 1.2, "earthwork_volume": 2000,
    })


def test_public_seed_only_uses_dongying_examples(db: Database):
    seed_public_data(db)
    projects = ProjectService(db).list()
    assert len(projects) == 2
    assert all(project["is_sample"] for project in projects)
    assert all("东营" in project["location"] for project in projects)
    assert all(project["source_url"].startswith("http") for project in projects)
    assert all(project["earthwork_volume"] is None for project in projects)
    assert db.all("SELECT * FROM knowledge_entries")


def test_outcome_classification_requires_both_metrics():
    classify = DiagnosisService.classify
    assert "报告书" in classify(5, 0)["type"]
    assert "报告书" in classify(0.1, 50000)["type"]
    assert "报告表" in classify(0.5, 1000)["type"]
    assert "无需" in classify(0.49, 999)["type"]
    assert "待判定" in classify(1.4, None)["type"]
    assert "待补充" in classify(None, None)["type"]
    with pytest.raises(ValueError):
        classify(-1, 0)


def test_project_update_preserves_snapshot(db: Database):
    service = ProjectService(db)
    project_id = make_project(db)
    service.update(project_id, {"scale": "1口井"})
    project = service.require(project_id)
    assert project["version"] == 2
    versions = db.all("SELECT * FROM versions WHERE project_id = ?", (project_id,))
    assert len(versions) == 2
    assert json.loads(versions[-1]["snapshot_json"])["name"] == "东营测试井场工程"


def test_document_import_recognition_and_hash(db: Database, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DYSWC_DATA_DIR", str(tmp_path / "data"))
    project_id = make_project(db)
    source = tmp_path / "设计说明.txt"
    source.write_text("东营井场，项目占地1.20公顷。", encoding="utf-8")
    service = DocumentService(db)
    document_id = service.import_file(project_id, source, "初步设计资料")
    assert service.verify_original(document_id)
    result = service.recognize(document_id)
    assert result["status"] == "待人工确认"
    service.confirm(document_id)
    document = db.get("documents", document_id)
    assert "1.20" in document["recognition_text"]
    assert document["status"] == "已确认可用"
    assert not (Path(document["stored_path"]).stat().st_mode & 0o200)


def test_reports_and_archive_are_real_files(db: Database, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DYSWC_DATA_DIR", str(tmp_path / "data"))
    project_id = make_project(db)
    service = ReportService(db)
    book = service.generate("plan_book", project_id)
    table = service.generate("plan_table", project_id)
    monitoring = service.generate("monitoring", project_id)
    assert Path(book["path"]).stat().st_size > 1000
    assert "工作稿" in "\n".join(p.text for p in Document(book["path"]).paragraphs)
    workbook = load_workbook(table["path"])
    assert {"方案表工作稿", "工程单元", "计算引用", "核查清单", "资料与证据"} <= set(workbook.sheetnames)
    assert "不包含监测" in "\n".join(p.text for p in Document(monitoring["path"]).paragraphs)
    package = ArchiveService(db).export_package(project_id, tmp_path / "审核包.zip", include_originals=False)
    assert package.stat().st_size > 1000
    backup = BackupService(db).create(tmp_path / "备份.zip")
    assert BackupService(db).inspect(backup)["format"] == "DYSWC-BACKUP-1"


def test_review_never_marks_sample_as_approved(db: Database):
    seed_public_data(db)
    project = ProjectService(db).list()[0]
    service = ReviewService(db)
    findings = service.run(project["id"])
    assert any(row["level"] == "一级" for row in findings)
    assert service.summary(project["id"])["major"] >= 1
    finding = findings[0]
    with pytest.raises(ValueError):
        service.resolve(finding["id"], "")
    service.resolve(finding["id"], "已回查公开来源，整改仅用于测试。")
    assert db.get("review_findings", finding["id"])["status"] == "已整改"


def test_gis_uses_actual_coordinates(db: Database, tmp_path: Path):
    source = tmp_path / "boundary.geojson"
    source.write_text(json.dumps({
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "properties": {"name": "测试井场"}, "geometry": {
            "type": "Polygon", "coordinates": [[[118.37, 37.87], [118.371, 37.87], [118.371, 37.871], [118.37, 37.871], [118.37, 37.87]]],
        }}],
    }), encoding="utf-8")
    service = GISService()
    info = service.inspect(source)
    assert info["feature_count"] == 1
    target = service.export_svg(source, tmp_path / "map.svg")
    text = target.read_text(encoding="utf-8")
    assert "118.3700000" in text
    assert "非测绘成果" in text


def test_model_key_is_encrypted(db: Database, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DYSWC_DATA_DIR", str(tmp_path / "secure"))
    service = ModelService(db)
    config_id = service.save({
        "name": "测试配置", "provider": "其他兼容接口", "base_url": "https://example.invalid/v1",
        "model": "test-model", "api_key": "secret-key", "task_type": "专家审核",
    })
    record = db.get("model_configs", config_id)
    assert "secret-key" not in record["api_key_encrypted"]
    assert service.list()[0]["has_key"] == 1
    assert (tmp_path / "secure" / ".model_key").stat().st_mode & 0o777 == 0o600


def test_diagnosis_persists_public_data_gap(db: Database):
    seed_public_data(db)
    project = ProjectService(db).list()[0]
    result = DiagnosisService(db).run(project["id"])
    assert result["classification"]["type"] == "报告书或报告表待判定"
    assert "挖填土石方总量" in result["missing_facts"]
    assert result["public_deliverable"].startswith("水土保持方案报告表")
    assert db.one("SELECT * FROM diagnoses WHERE project_id = ?", (project["id"],))


def test_backup_can_restore_database(tmp_path: Path, monkeypatch):
    data_root = tmp_path / "restore-data"
    monkeypatch.setenv("DYSWC_DATA_DIR", str(data_root))
    database = Database(data_root / "water_soil.db")
    projects = ProjectService(database)
    project_id = make_project(database)
    backups = BackupService(database)
    backup = backups.create(tmp_path / "可恢复备份.zip")
    projects.update(project_id, {"name": "备份后的新名称"})
    safety = backups.restore_and_close(backup)
    assert safety.is_file()
    restored = Database(data_root / "water_soil.db")
    try:
        assert restored.get("projects", project_id)["name"] == "东营测试井场工程"
        assert restored.integrity_check() == "ok"
    finally:
        restored.close()
