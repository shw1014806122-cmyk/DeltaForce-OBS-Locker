from __future__ import annotations

import json
import os
import zipfile
from pathlib import Path

import pytest
from docx import Document
from openpyxl import load_workbook

from app.constants import EXPERTS, EXTERNAL_REVIEW_STATEMENT
from app.database import Database
from app.seed import seed_public_data
from app.services.archive import ArchiveService
from app.services.backup import BackupService
from app.services.calculations import CalculationService
from app.services.cad import CADService
from app.services.diagnostics import DiagnosisService
from app.services.documents import DocumentService
from app.services.gis import GISService
from app.services.knowledge import KnowledgeService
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
    assert BackupService(db).inspect(backup)["format"] == "DYSWC-BACKUP-2"


def test_templates_preserve_versions_calculation_inputs_and_evidence(
    db: Database, tmp_path: Path, monkeypatch
):
    monkeypatch.setenv("DYSWC_DATA_DIR", str(tmp_path / "template-data"))
    project_id = make_project(db)
    source = tmp_path / "原始设计.txt"
    source.write_text("仅用于模板追溯测试的原始资料。", encoding="utf-8")
    documents = DocumentService(db)
    document_id = documents.import_file(project_id, source, "初步设计资料")
    documents.recognize(document_id)
    documents.confirm(document_id)
    document = db.get("documents", document_id)

    calculations = CalculationService(db)
    erosion = calculations.erosion(
        project_id,
        {"area_hm2": 1, "background_modulus": 100, "disturbed_modulus": 200, "years": 1},
        "经人工核对的设计资料",
    )
    reports = ReportService(db)
    reports.add_monitoring(project_id, {
        "monitored_at": "2026-01-01", "location": "测试监测点", "personnel": "测试人员",
        "condition_text": "测试现场记录", "disturbed_area": 1,
        "source_note": "原始监测记录", "confirmed": 1,
    })
    monitoring_summary = calculations.monitoring_summary(project_id, "监测汇总核查")
    reports.add_acceptance(project_id, {
        "measure_name": "排水沟", "category": "工程措施", "design_quantity": 10,
        "actual_quantity": 9, "unit": "m³", "design_source": "测试设计图纸",
        "actual_source": "实际完成测量记录", "status": "已复核",
    })
    acceptance_summary = calculations.acceptance_summary(project_id, "验收数量核查")

    book = reports.generate("plan_book", project_id)
    table = reports.generate("plan_table", project_id)
    monitoring = reports.generate("monitoring", project_id)
    acceptance = reports.generate("acceptance", project_id)

    def docx_text(path: str) -> str:
        document_file = Document(path)
        return "\n".join([
            *[paragraph.text for paragraph in document_file.paragraphs],
            *[cell.text for table_item in document_file.tables for row in table_item.rows for cell in row.cells],
        ])

    book_text = docx_text(book["path"])
    assert "V1" in book_text and "东营测试井场工程" in book_text
    assert erosion["id"] in book_text and "经人工核对的设计资料" in book_text
    assert "原始设计.txt" in book_text and document["sha256"] in book_text
    assert "E-001" in book_text and "工作稿（不得直接报审或验收）" in book_text

    workbook = load_workbook(table["path"])
    assert {"指标与措施", "法规与标准检索"} <= set(workbook.sheetnames)
    assert "V1" in workbook["方案表工作稿"]["A1"].value
    workbook_text = "\n".join(
        str(cell.value or "") for sheet in workbook.worksheets for row in sheet.iter_rows() for cell in row
    )
    assert erosion["id"] in workbook_text and "原始设计.txt" in workbook_text
    assert "经人工核对的设计资料" in workbook_text and "E-001" in workbook_text

    monitoring_text = docx_text(monitoring["path"])
    assert "M-001" in monitoring_text and "原始监测记录" in monitoring_text
    assert monitoring_summary["id"] in monitoring_text and "不推断未开展的监测工作" in monitoring_text
    acceptance_text = docx_text(acceptance["path"])
    assert "A-001" in acceptance_text and "实际完成测量记录" in acceptance_text
    assert acceptance_summary["id"] in acceptance_text
    assert "不自动生成验收合格结论" in acceptance_text


def test_quality_gate_binds_external_review_and_controls_delivery(
    db: Database, tmp_path: Path, monkeypatch
):
    monkeypatch.setenv("DYSWC_DATA_DIR", str(tmp_path / "gate-data"))
    projects = ProjectService(db)
    project_id = make_project(db)
    reports = ReportService(db)
    deliverable = reports.generate("plan_book", project_id)

    with pytest.raises(ValueError, match="质量门通过记录"):
        projects.set_status(project_id, "已交付")
    with pytest.raises(ValueError, match="外部专业审核"):
        reports.apply_quality_gate(deliverable["id"], "missing-review", "测试操作人")
    blocked = db.get("quality_gates", db.one(
        "SELECT id FROM quality_gates ORDER BY created_at DESC LIMIT 1"
    )["id"])
    assert blocked["status"] == "阻断"
    assert db.get("deliverables", deliverable["id"])["status"] == "工作稿"

    source = tmp_path / "真实原始资料.txt"
    source.write_text("质量门测试用原始项目资料。", encoding="utf-8")
    documents = DocumentService(db)
    document_id = documents.import_file(project_id, source, "初步设计资料")
    documents.recognize(document_id)
    documents.confirm(document_id)
    projects.add_unit(project_id, {
        "name": "测试井场", "unit_type": "井场工程", "total_area": 1.2,
        "permanent_area": 0.8, "temporary_area": 0.4, "disturbed_area": 1.2,
        "source_note": "真实原始资料.txt", "confirmed": 1,
    })
    calculations = CalculationService(db)
    land = calculations.land_summary(project_id, "真实原始资料.txt")
    erosion = calculations.erosion(
        project_id,
        {"area_hm2": 1.2, "background_modulus": 100, "disturbed_modulus": 200, "years": 1},
        "真实原始资料.txt",
    )
    calculations.confirm(land["id"])
    calculations.confirm(erosion["id"])
    review = ReviewService(db)
    review.run(project_id)
    for finding in review.findings(project_id, include_resolved=False):
        review.resolve(finding["id"], "测试处置：已回查资料并记录不适用或整改依据。")

    # 数据和审核状态已变化，旧版本不能放行；重新生成后再送外部审核。
    stale_deliverable = deliverable
    deliverable = reports.generate("plan_book", project_id)
    signed = tmp_path / "外部审核签署意见.txt"
    signed.write_text("测试用外部专业审核签署意见。", encoding="utf-8")
    signed_document_id = documents.import_file(project_id, signed, "外部专业审核")
    review_values = {
        "deliverable_id": deliverable["id"], "document_id": signed_document_id,
        "reviewer_name": "测试外部审核员", "organization": "测试审核机构",
        "professional_title": "测试专业职称", "expertise": "水土保持专家",
        "reviewed_at": deliverable["created_at"][:10], "review_scope": "成果全文及计算记录",
        "conclusion": "通过", "opinion": "测试审核意见，不构成真实项目审核。",
    }
    with pytest.raises(ValueError, match="责任声明"):
        reports.add_external_review(project_id, {
            **review_values, "responsibility_statement": "同意",
        })
    stale_review_id = reports.add_external_review(project_id, {
        **review_values, "deliverable_id": stale_deliverable["id"],
        "responsibility_statement": EXTERNAL_REVIEW_STATEMENT,
    })
    with pytest.raises(ValueError, match="须重新生成工作稿"):
        reports.apply_quality_gate(stale_deliverable["id"], stale_review_id, "测试操作人")
    external_review_id = reports.add_external_review(project_id, {
        **review_values, "responsibility_statement": EXTERNAL_REVIEW_STATEMENT,
    })
    external_review = db.get("external_reviews", external_review_id)
    assert external_review["reviewer_name"] == "测试外部审核员"
    assert external_review["document_id"] == signed_document_id

    gate = reports.apply_quality_gate(deliverable["id"], external_review_id, "测试质量门操作人")
    assert gate["status"] == "通过"
    assert gate["project_version"] == projects.require(project_id)["version"]
    assert len(gate["deliverable_sha256"]) == 64
    assert db.get("deliverables", deliverable["id"])["status"] == "质量门通过·待签章"
    projects.set_status(project_id, "已交付")
    assert projects.require(project_id)["status"] == "已交付"
    with pytest.raises(ValueError, match="不能直接修改"):
        projects.update(project_id, {"scale": "交付后直接修改"})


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


def test_multi_model_review_preserves_independent_opinions_and_dispositions(db: Database, tmp_path: Path):
    project_id = make_project(db)
    config_ids = []
    for index in range(2):
        config_ids.append(db.insert("model_configs", {
            "name": f"测试模型{index + 1}", "provider": f"测试供应商{index + 1}",
            "base_url": "https://example.invalid/v1", "model": f"model-{index + 1}",
            "task_type": "AI专家复核", "created_at": "2026-01-01T00:00:00+08:00",
        }))

    class FakeModels:
        def __init__(self):
            self.calls = []

        def chat(self, config_id, messages):
            self.calls.append((config_id, messages))
            expert = next(item for item in EXPERTS if f"“{item}”" in messages[0]["content"])
            if expert == "造价专家":
                raise RuntimeError("模拟接口限流")
            return f"{config_id} / {expert}：独立原始意见"

    service = ReviewService(db)
    assignments = {expert: config_ids[index % 2] for index, expert in enumerate(EXPERTS)}
    fake = FakeModels()
    result = service.run_online(project_id, assignments, fake, "测试复核操作人")
    assert result == {"run_id": result["run_id"], "status": "部分失败", "succeeded": 7, "failed": 1}
    assert len(fake.calls) == 8
    assert len({call[1][0]["content"] for call in fake.calls}) == 8
    assert len({call[1][1]["content"] for call in fake.calls}) == 1
    run = db.get("ai_review_runs", result["run_id"])
    assert len(run["input_sha256"]) == 64
    assert run["requested_by"] == "测试复核操作人"
    opinions = service.online_opinions(project_id)
    assert len(opinions) == 8
    assert len({row["id"] for row in opinions}) == 8
    assert next(row for row in opinions if row["expert"] == "造价专家")["status"] == "调用失败"

    opinion = next(row for row in opinions if row["expert"] == "水土保持专家")
    finding_id = service.dispose_online(
        opinion["id"], "采纳", "已回查测试资料，作为待整改线索。", "测试处置人", "核对防治责任范围", "二级",
    )
    updated = db.get("ai_review_opinions", opinion["id"])
    assert updated["raw_opinion"] == opinion["raw_opinion"]
    assert updated["finding_id"] == finding_id
    finding = db.get("review_findings", finding_id)
    assert finding["status"] == "待整改"
    assert "AI整改线索" in finding["title"]
    assert "不是人工专家签署意见" in finding["detail"]
    with pytest.raises(ValueError, match="登记一次"):
        service.dispose_online(opinion["id"], "驳回", "重复处置", "测试处置人")
    failed = next(row for row in opinions if row["status"] == "调用失败")
    with pytest.raises(ValueError):
        service.dispose_online(failed["id"], "仅记录", "失败项不得处置为意见", "测试处置人")
    assert len(db.all("SELECT * FROM ai_review_dispositions")) == 1

    package = ArchiveService(db).export_package(project_id, tmp_path / "AI审核留痕.zip", include_originals=False)
    with zipfile.ZipFile(package) as archive:
        manifest = json.loads(archive.read("项目档案.json"))
    assert len(manifest["ai_review_runs"]) == 1
    assert len(manifest["ai_review_opinions"]) == 8
    assert manifest["ai_review_dispositions"][0]["operator"] == "测试处置人"


def test_cad_dxf_import_validates_real_entities(tmp_path: Path):
    source = tmp_path / "测试图.dxf"
    source.write_text("\n".join([
        "0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1027",
        "9", "$INSUNITS", "70", "6", "0", "ENDSEC",
        "0", "SECTION", "2", "ENTITIES",
        "0", "LINE", "8", "井场边界", "10", "100.0", "20", "200.0", "11", "110.0", "21", "210.0",
        "0", "LWPOLYLINE", "8", "道路", "90", "3", "70", "1",
        "10", "200.0", "20", "300.0", "10", "201.0", "20", "300.0", "10", "201.0", "20", "301.0",
        "0", "ENDSEC", "0", "EOF",
    ]), encoding="utf-8")
    info = CADService().inspect(source)
    assert info["version"] == "AC1027"
    assert info["unit_name"] == "米"
    assert info["entity_count"] == 2
    assert info["entity_counts"] == {"LINE": 1, "LWPOLYLINE": 1}
    assert info["coordinate_bounds"] == [100.0, 200.0, 201.0, 301.0]
    assert info["layers"] == {"井场边界": 1, "道路": 1}

    invalid = tmp_path / "顶点数不一致.dxf"
    invalid.write_text(source.read_text(encoding="utf-8").replace("90\n3", "90\n4"), encoding="utf-8")
    with pytest.raises(ValueError, match="声明4个顶点"):
        CADService().inspect(invalid)
    with pytest.raises(ValueError, match="ASCII DXF"):
        CADService().inspect(tmp_path / "图纸.dwg")


def test_gis_validates_and_exports_multi_geometries(tmp_path: Path):
    source = tmp_path / "multi.geojson"
    data = {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "properties": {"name": "监测点"}, "geometry": {
                "type": "MultiPoint", "coordinates": [[118.1, 37.1], [118.2, 37.2]],
            }},
            {"type": "Feature", "properties": {"name": "排水线"}, "geometry": {
                "type": "MultiLineString", "coordinates": [
                    [[118.1, 37.1], [118.15, 37.15]], [[118.2, 37.2], [118.25, 37.25]],
                ],
            }},
        ],
    }
    source.write_text(json.dumps(data), encoding="utf-8")
    service = GISService()
    info = service.inspect(source)
    assert info["geometry_counts"] == {"MultiPoint": 1, "MultiLineString": 1}
    svg = service.export_svg(source, tmp_path / "multi.svg").read_text(encoding="utf-8")
    assert svg.count("<circle") == 2
    assert svg.count("<polyline") == 2

    data["features"][0]["geometry"] = {
        "type": "Polygon", "coordinates": [[[118, 37], [118.1, 37], [118.1, 37.1], [118, 37.1]]],
    }
    source.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="线性环未闭合"):
        service.inspect(source)


def test_knowledge_search_combines_keywords_and_filters(db: Database):
    service = KnowledgeService(db)
    base = {
        "category": "国家法规", "content": "水土保持核查测试内容", "number": "TEST-1",
        "issuer": "测试发布机构", "status": "有效", "region": "东营市",
        "source_url": "https://example.invalid/source",
    }
    first_id = service.add({**base, "title": "测试有效法规"})
    service.add({**base, "title": "测试失效法规", "status": "已废止", "number": "TEST-2"})
    service.add({**base, "title": "其他区域法规", "region": "其他区域", "number": "TEST-3"})
    assert [row["id"] for row in service.search("水土保持 核查", status="有效", region="东营市")] == [first_id]
    assert len(service.search("TEST", category="国家法规")) == 3
    assert len(service.search("不存在的关键词")) == 0
    with pytest.raises(ValueError, match="来源地址"):
        service.add({"title": "无来源条目", "content": "不得保存"})


def test_model_url_security_rejects_plaintext_remote_and_embedded_credentials(db: Database, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DYSWC_DATA_DIR", str(tmp_path / "model-security"))
    service = ModelService(db)
    base = {"name": "安全测试", "provider": "其他兼容接口", "model": "test-model"}
    with pytest.raises(ValueError, match="HTTPS"):
        service.save({**base, "base_url": "http://example.com/v1"})
    with pytest.raises(ValueError, match="不得包含"):
        service.save({**base, "base_url": "https://user:password@example.com/v1"})
    with pytest.raises(ValueError, match="不得包含"):
        service.save({**base, "base_url": "https://example.com/v1?api_key=secret"})
    local_id = service.save({**base, "base_url": "http://127.0.0.1:8000/v1"})
    assert db.get("model_configs", local_id)["base_url"] == "http://127.0.0.1:8000/v1"
    db.update("model_configs", local_id, {"base_url": "http://192.0.2.1/v1"})
    with pytest.raises(ValueError, match="HTTPS"):
        service.test_connection(local_id)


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
    stale = data_root / "projects" / "备份后新增的旧档案.txt"
    stale.write_text("恢复后不应继续存在", encoding="utf-8")
    safety = backups.restore_and_close(backup)
    assert safety.is_file()
    assert not stale.exists()
    restored = Database(data_root / "water_soil.db")
    try:
        assert restored.get("projects", project_id)["name"] == "东营测试井场工程"
        assert restored.integrity_check() == "ok"
    finally:
        restored.close()


def test_backup_rejects_tampered_project_file(tmp_path: Path, monkeypatch):
    data_root = tmp_path / "tamper-data"
    monkeypatch.setenv("DYSWC_DATA_DIR", str(data_root))
    database = Database(data_root / "water_soil.db")
    try:
        project_id = make_project(database)
        source = tmp_path / "原始资料.txt"
        source.write_text("用于备份篡改测试的真实字节。", encoding="utf-8")
        DocumentService(database).import_file(project_id, source, "初步设计资料")
        backups = BackupService(database)
        backup = backups.create(tmp_path / "完整备份.zip")
        manifest = backups.inspect(backup)
        assert len(manifest["files"]) == 1
        assert manifest["model_key_included"] is False
        with zipfile.ZipFile(backup) as archive:
            members = {name: archive.read(name) for name in archive.namelist()}
        changed = next(iter(manifest["files"]))
        members[changed] = b"X" + members[changed][1:]
        tampered = tmp_path / "被篡改备份.zip"
        with zipfile.ZipFile(tampered, "w") as archive:
            for name, content in members.items():
                archive.writestr(name, content)
        with pytest.raises(ValueError, match="SHA-256"):
            backups.inspect(tampered)
        assert database.get("projects", project_id) is not None
    finally:
        database.close()
