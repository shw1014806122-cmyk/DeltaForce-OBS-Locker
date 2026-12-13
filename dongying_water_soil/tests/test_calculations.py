from __future__ import annotations

import json
import math
from collections.abc import Iterator
from typing import Any

import pytest

from app.database import Database, utc_now
from app.services.calculations import CalculationError, CalculationService

SOURCE = "经人工核对的设计资料"


@pytest.fixture
def db(tmp_path: Any) -> Iterator[Database]:
    database = Database(tmp_path / "calculations.db")
    yield database
    database.close()


@pytest.fixture
def project_id(db: Database) -> str:
    now = utc_now()
    db.insert(
        "projects",
        {
            "id": "project-1",
            "code": "DY-TEST-001",
            "name": "计算测试项目",
            "created_at": now,
            "updated_at": now,
        },
    )
    return "project-1"


@pytest.fixture
def service(db: Database) -> CalculationService:
    return CalculationService(db)


def add_unit(
    db: Database,
    project_id: str,
    name: str = "井场",
    confirmed: int = 1,
    **areas: Any,
) -> str:
    values = {
        "total_area": 1,
        "permanent_area": 0.6,
        "temporary_area": 0.4,
        "disturbed_area": 0.8,
        **areas,
    }
    return db.insert(
        "engineering_units",
        {
            "project_id": project_id,
            "name": name,
            "unit_type": "井场工程",
            "confirmed": confirmed,
            "created_at": utc_now(),
            **values,
        },
    )


def add_monitoring(
    db: Database,
    project_id: str,
    monitored_at: str = "2026-01-01",
    location: str = "井场监测点",
    disturbed_area: float | None = 1,
    confirmed: int = 1,
    **overrides: Any,
) -> str:
    values = {
        "project_id": project_id,
        "monitored_at": monitored_at,
        "location": location,
        "personnel": "测试监测人员",
        "condition_text": "依据测试原始记录录入",
        "source_note": "测试原始监测记录",
        "disturbed_area": disturbed_area,
        "confirmed": confirmed,
        "created_at": utc_now(),
        **overrides,
    }
    return db.insert("monitoring_records", values)


def add_acceptance(
    db: Database,
    project_id: str,
    measure_name: str = "排水沟",
    category: str = "工程措施",
    design_quantity: float | None = 100,
    actual_quantity: float | None = 95,
    unit: str = "m³",
    status: str = "已复核",
    **overrides: Any,
) -> str:
    values = {
        "project_id": project_id,
        "measure_name": measure_name,
        "category": category,
        "design_quantity": design_quantity,
        "actual_quantity": actual_quantity,
        "unit": unit,
        "design_source": "测试设计文件",
        "actual_source": "测试现场核查记录",
        "status": status,
        "created_at": utc_now(),
        **overrides,
    }
    return db.insert("acceptance_records", values)


def result_of(record: dict[str, Any]) -> dict[str, Any]:
    return json.loads(record["result_json"])


def earthwork_values() -> dict[str, float]:
    return {
        "excavation": 100,
        "fill": 110,
        "borrow": 20,
        "discard": 10,
        "transfer_in": 5,
        "transfer_out": 5,
        "topsoil_strip": 10,
        "topsoil_reuse": 8,
    }


def test_land_summary_only_confirmed_warns_and_persists(
    db: Database, service: CalculationService, project_id: str
) -> None:
    add_unit(
        db, project_id, "一号井场", total_area=2, permanent_area=1,
        temporary_area=1, disturbed_area=1.5,
    )
    add_unit(
        db, project_id, "施工便道", total_area=1.5, permanent_area=0.8,
        temporary_area=0.5, disturbed_area=1.4,
    )
    add_unit(
        db, project_id, "未确认单元", confirmed=0, total_area=99,
        permanent_area=90, temporary_area=9, disturbed_area=99,
    )

    record = service.land_summary(project_id, "《初步设计》占地汇总表")
    result = result_of(record)

    assert result["total"] == pytest.approx(3.5)
    assert result["permanent"] == pytest.approx(1.8)
    assert result["temporary"] == pytest.approx(1.5)
    assert result["disturbed"] == pytest.approx(2.9)
    assert result["unit_count"] == 2
    assert len(result["warnings"]) == 1
    assert "施工便道" in result["warnings"][0]
    assert record["status"] == "独立复核通过"
    assert record["review_status"] == "待人工确认"
    assert record["formula_version"] == "1.0"
    assert record["created_at"]
    assert "《初步设计》" in record["sources_json"]
    assert "施工便道" in record["input_json"]
    assert "\\u65bd" not in record["input_json"]

    confirmed = service.confirm(record["id"])
    assert confirmed["review_status"] == "人工已确认"
    assert db.get("calculation_records", record["id"]) == confirmed


def test_land_summary_rejects_unconfirmed_missing_and_negative_areas(
    db: Database, service: CalculationService, project_id: str
) -> None:
    add_unit(db, project_id, confirmed=0)
    with pytest.raises(CalculationError, match="没有已确认"):
        service.land_summary(project_id, SOURCE)

    db.execute("DELETE FROM engineering_units")
    add_unit(db, project_id, permanent_area=None)
    with pytest.raises(CalculationError, match="permanent_area"):
        service.land_summary(project_id, SOURCE)

    db.execute("DELETE FROM engineering_units")
    add_unit(db, project_id, total_area=-1, permanent_area=0, temporary_area=0)
    with pytest.raises(CalculationError, match="非负"):
        service.land_summary(project_id, SOURCE)
    assert service.list_records(project_id) == []


def test_earthwork_balance_difference_and_topsoil_check(
    service: CalculationService, project_id: str
) -> None:
    balanced = result_of(service.earthwork(project_id, earthwork_values(), SOURCE))
    assert balanced == {
        "supply": 125,
        "demand": 125,
        "difference": 0,
        "balanced": True,
        "topsoil_sufficient": True,
    }

    values = {**earthwork_values(), "borrow": 15, "topsoil_strip": 5}
    unbalanced_record = service.earthwork(project_id, values, SOURCE)
    unbalanced = result_of(unbalanced_record)
    assert unbalanced["supply"] == 120
    assert unbalanced["demand"] == 125
    assert unbalanced["difference"] == -5
    assert unbalanced["balanced"] is False
    assert unbalanced["topsoil_sufficient"] is False
    assert unbalanced_record["status"] == "独立复核通过"


def test_erosion_formula_and_zero_area_boundary(
    service: CalculationService, project_id: str
) -> None:
    record = service.erosion(
        project_id,
        {
            "area_hm2": 200,
            "background_modulus": 500,
            "disturbed_modulus": 1200,
            "years": 2,
        },
        SOURCE,
    )
    result = result_of(record)
    assert result["area_km2"] == 2
    assert result["background_loss"] == 2000
    assert result["disturbed_loss"] == 4800
    assert result["additional_loss"] == 2800
    assert record["status"] == "独立复核通过"

    zero = result_of(service.erosion(
        project_id,
        {"area_hm2": 0, "background_modulus": 500, "disturbed_modulus": 1200, "years": 2},
        SOURCE,
    ))
    assert zero["background_loss"] == zero["disturbed_loss"] == zero["additional_loss"] == 0


@pytest.mark.parametrize(
    ("indicator_key", "values", "target", "expected", "unit", "meets_target"),
    [
        ("control_degree", {"treated": 90, "eroded": 100}, 95, 90, "%", False),
        ("control_ratio", {"allowable": 200, "after": 250}, 0.8, 0.8, "ratio", True),
        ("residue_protection", {"protected": 95, "total": 100}, 95, 95, "%", True),
        ("topsoil_protection", {"protected": 90, "total": 100}, 95, 90, "%", False),
        ("vegetation_recovery", {"recovered": 80, "recoverable": 100}, 80, 80, "%", True),
        ("vegetation_coverage", {"vegetation": 30, "total_area": 100}, 25, 30, "%", True),
    ],
)
def test_all_six_indicators(
    service: CalculationService,
    project_id: str,
    indicator_key: str,
    values: dict[str, float],
    target: float,
    expected: float,
    unit: str,
    meets_target: bool,
) -> None:
    record = service.indicator(project_id, indicator_key, values, target, SOURCE)
    result = result_of(record)
    assert result["indicator_key"] == indicator_key
    assert result["value"] == pytest.approx(expected)
    assert result["target"] == pytest.approx(target)
    assert result["unit"] == unit
    assert result["meets_target"] is meets_target
    assert record["status"] == "独立复核通过"


@pytest.mark.parametrize(
    ("kind", "values", "expected", "unit"),
    [
        (
            "drainage_ditch",
            {"length": 100, "bottom": 2, "side_slope": 1.5, "height": 2},
            1000,
            "m³",
        ),
        ("land_treatment", {"area_hm2": 2.5}, 2.5, "hm²"),
        (
            "planting",
            {"area_hm2": 1, "row_spacing": 3, "plant_spacing": 2},
            1667,
            "株",
        ),
        ("seeding", {"area_hm2": 2.5, "rate_kg_hm2": 30}, 75, "kg"),
        ("temporary_cover", {"length": 12.5, "width": 4}, 50, "m²"),
        ("topsoil_stripping", {"area_hm2": 2, "thickness_m": 0.3}, 6000, "m³"),
        ("sediment_basin", {"length": 4, "width": 3, "depth": 2}, 24, "m³"),
        ("slope_protection", {"length": 20, "slope_length": 2.5}, 50, "m²"),
    ],
)
def test_measure_formulas(
    service: CalculationService,
    project_id: str,
    kind: str,
    values: dict[str, float],
    expected: float,
    unit: str,
) -> None:
    record = service.measure(project_id, kind, values, SOURCE)
    result = result_of(record)
    assert result["kind"] == kind
    assert result["quantity"] == pytest.approx(expected)
    assert result["unit"] == unit
    assert record["status"] == "独立复核通过"


def test_monitoring_summary_uses_only_confirmed_traceable_records(
    db: Database, service: CalculationService, project_id: str
) -> None:
    add_monitoring(
        db, project_id, "2026-01-03", "道路监测点", 1.5,
        photo_path="", source_note="原始记录B",
    )
    add_monitoring(
        db, project_id, "2026-01-01", "井场监测点", 1.0,
        photo_path="现场照片A.jpg", longitude=118.5, latitude=37.8,
        issues_text="测试问题", rectification_text="测试整改记录", source_note="原始记录A",
    )
    add_monitoring(
        db, project_id, "2026-01-02", "未确认点", 99, confirmed=0,
        source_note="不得纳入汇总",
    )
    add_monitoring(
        db, project_id, "2026-01-04", "管线监测点", None,
        longitude=118.6, latitude=37.9, source_note="原始记录C",
    )

    record = service.monitoring_summary(project_id, "监测汇总核查记录")
    result = result_of(record)

    assert result["record_count"] == 3
    assert result["excluded_unconfirmed_count"] == 1
    assert result["monitoring_day_count"] == 3
    assert result["start_date"] == "2026-01-01"
    assert result["end_date"] == "2026-01-04"
    assert result["coverage_days"] == 3
    assert result["location_count"] == 3
    assert result["photo_record_count"] == 1
    assert result["coordinate_record_count"] == 2
    assert result["issue_record_count"] == 1
    assert result["rectification_note_count"] == 1
    assert result["disturbed_observation_count"] == 2
    assert result["first_disturbed_area"] == 1
    assert result["latest_disturbed_area"] == 1.5
    assert result["disturbed_change"] == pytest.approx(0.5)
    assert result["max_disturbed_area"] == 1.5
    assert any("未填写扰动面积" in warning for warning in result["warnings"])
    assert "不推断缺失时段" in result["conclusion_boundary"]
    saved_inputs = json.loads(record["input_json"])["confirmed_records"]
    assert [row["location"] for row in saved_inputs] == ["井场监测点", "道路监测点", "管线监测点"]
    assert all(row["location"] != "未确认点" for row in saved_inputs)
    sources = json.loads(record["sources_json"])
    assert "监测汇总核查记录" in sources
    assert any("原始记录A" in item for item in sources)
    assert record["status"] == "独立复核通过"


def test_monitoring_summary_rejects_missing_confirmation_invalid_date_and_areas(
    db: Database, service: CalculationService, project_id: str
) -> None:
    add_monitoring(db, project_id, confirmed=0)
    with pytest.raises(CalculationError, match="没有已确认"):
        service.monitoring_summary(project_id, SOURCE)

    db.execute("DELETE FROM monitoring_records")
    add_monitoring(db, project_id, monitored_at="2026/01/01")
    with pytest.raises(CalculationError, match="YYYY-MM-DD"):
        service.monitoring_summary(project_id, SOURCE)

    db.execute("DELETE FROM monitoring_records")
    add_monitoring(db, project_id, source_note="")
    with pytest.raises(CalculationError, match="原始记录来源"):
        service.monitoring_summary(project_id, SOURCE)

    db.execute("DELETE FROM monitoring_records")
    add_monitoring(db, project_id, disturbed_area=-1)
    with pytest.raises(CalculationError, match="非负"):
        service.monitoring_summary(project_id, SOURCE)
    assert service.list_records(project_id) == []


def test_acceptance_summary_groups_by_unit_and_never_claims_acceptance(
    db: Database, service: CalculationService, project_id: str
) -> None:
    add_acceptance(db, project_id, design_quantity=100, actual_quantity=95)
    add_acceptance(
        db, project_id, "种草", "植物措施", 2, 2.5, "hm²",
        design_source="批复措施表", actual_source="现场测量表",
    )
    add_acceptance(
        db, project_id, "设计变更核查", "设计变更", None, None, "",
        design_source="", actual_source="",
    )
    add_acceptance(
        db, project_id, "未复核排水沟", actual_quantity=1000, status="待整改",
    )

    record = service.acceptance_summary(project_id, "验收数量复核记录")
    result = result_of(record)
    groups = {group["category"]: group for group in result["groups"]}

    assert result["verified_record_count"] == 3
    assert result["excluded_unreviewed_count"] == 1
    assert result["quantified_record_count"] == 2
    assert result["unquantified_record_count"] == 1
    assert groups["工程措施"]["design_total"] == 100
    assert groups["工程措施"]["actual_total"] == 95
    assert groups["工程措施"]["completion_rate"] == 95
    assert groups["植物措施"]["completion_rate"] == 125
    assert "overall_completion_rate" not in result
    assert "不自动生成验收通过结论" in result["conclusion_boundary"]
    assert any("超过设计量" in warning for warning in result["warnings"])
    assert any("待核查或待整改" in warning for warning in result["warnings"])
    sources = json.loads(record["sources_json"])
    assert any("批复措施表" in item and "现场测量表" in item for item in sources)
    assert record["status"] == "独立复核通过"


def test_acceptance_summary_zero_design_and_invalid_records(
    db: Database, service: CalculationService, project_id: str
) -> None:
    with pytest.raises(CalculationError, match="没有已复核"):
        service.acceptance_summary(project_id, SOURCE)

    add_acceptance(db, project_id, design_quantity=0, actual_quantity=2)
    record = service.acceptance_summary(project_id, SOURCE)
    group = result_of(record)["groups"][0]
    assert group["design_total"] == 0
    assert group["actual_total"] == 2
    assert group["completion_rate"] is None
    assert any("设计量合计为0" in item for item in result_of(record)["warnings"])

    add_acceptance(db, project_id, "缺少单位", unit="")
    with pytest.raises(CalculationError, match="计量单位"):
        service.acceptance_summary(project_id, SOURCE)
    db.execute("DELETE FROM acceptance_records WHERE measure_name = '缺少单位'")
    add_acceptance(db, project_id, "负数实际量", actual_quantity=-1)
    with pytest.raises(CalculationError, match="非负"):
        service.acceptance_summary(project_id, SOURCE)
    db.execute("DELETE FROM acceptance_records WHERE measure_name = '负数实际量'")
    add_acceptance(db, project_id, "缺少设计来源", design_source="")
    with pytest.raises(CalculationError, match="设计来源"):
        service.acceptance_summary(project_id, SOURCE)
    assert len(service.list_records(project_id)) == 1


def test_hydraulic_formulas_and_zero_slope_boundary(
    service: CalculationService, project_id: str
) -> None:
    rational = result_of(service.hydraulic_rational(
        project_id,
        {"runoff_coefficient": 0.6, "rainfall_mm_h": 50, "area_km2": 2},
        SOURCE,
    ))
    assert rational["flow_m3_s"] == pytest.approx(16.68)
    assert rational["unit"] == "m³/s"

    manning_values = {"roughness": 0.03, "area": 12, "hydraulic_radius": 1.5, "slope": 0.01}
    manning_record = service.hydraulic_manning(project_id, manning_values, SOURCE)
    manning = result_of(manning_record)
    expected = (1 / 0.03) * 12 * 1.5 ** (2 / 3) * 0.01 ** 0.5
    assert manning["flow_m3_s"] == pytest.approx(expected)
    assert manning_record["status"] == "独立复核通过"

    zero = result_of(service.hydraulic_manning(
        project_id, {**manning_values, "slope": 0}, SOURCE
    ))
    assert zero["flow_m3_s"] == 0


def test_hydraulic_trapezoid_geometry_flow_and_boundaries(
    service: CalculationService, project_id: str
) -> None:
    values = {
        "bottom": 2,
        "side_slope": 1.5,
        "water_depth": 1,
        "roughness": 0.03,
        "slope": 0.01,
    }
    record = service.hydraulic_trapezoid(project_id, values, SOURCE)
    result = result_of(record)
    area = 3.5
    perimeter = 2 + 2 * math.sqrt(1 + 1.5**2)
    radius = area / perimeter
    assert result["area_m2"] == pytest.approx(area)
    assert result["wetted_perimeter_m"] == pytest.approx(perimeter)
    assert result["hydraulic_radius_m"] == pytest.approx(radius)
    assert result["flow_m3_s"] == pytest.approx(
        area * radius ** (2 / 3) * math.sqrt(0.01) / 0.03
    )
    assert "不替代设计洪水" in record["formula"]
    assert record["status"] == "独立复核通过"

    zero = result_of(service.hydraulic_trapezoid(project_id, {**values, "slope": 0}, SOURCE))
    assert zero["flow_m3_s"] == 0
    for key in ("bottom", "water_depth", "roughness"):
        with pytest.raises(CalculationError, match=key):
            service.hydraulic_trapezoid(project_id, {**values, key: 0}, SOURCE)
    with pytest.raises(CalculationError, match="非负"):
        service.hydraulic_trapezoid(project_id, {**values, "side_slope": -1}, SOURCE)


def test_investment_breakdown_contingency_and_unicode_persistence(
    service: CalculationService, project_id: str
) -> None:
    record = service.investment(
        project_id,
        {
            "items": [
                {"name": "排水沟", "quantity": 2, "unit_price": 100, "category": "工程措施"},
                {"name": "种草", "quantity": 3, "unit_price": 50, "category": "植物措施"},
            ],
            "independent_fee": 50,
            "contingency_rate": 10,
            "compensation": 20,
        },
        "经审定概算与补偿标准",
    )
    result = result_of(record)
    assert [item["amount"] for item in result["items"]] == [200, 150]
    assert result["items_subtotal"] == 350
    assert result["direct_cost"] == 400
    assert result["contingency"] == 40
    assert result["compensation"] == 20
    assert result["total"] == 460
    assert "排水沟" in record["input_json"]
    assert "工程措施" in record["result_json"]
    assert record["status"] == "独立复核通过"


def test_empty_source_rejected_by_every_calculation_method(
    service: CalculationService, project_id: str
) -> None:
    calls = [
        lambda source: service.land_summary(project_id, source),
        lambda source: service.earthwork(project_id, {}, source),
        lambda source: service.erosion(project_id, {}, source),
        lambda source: service.indicator(project_id, "control_degree", {}, 1, source),
        lambda source: service.measure(project_id, "land_treatment", {}, source),
        lambda source: service.hydraulic_rational(project_id, {}, source),
        lambda source: service.hydraulic_manning(project_id, {}, source),
        lambda source: service.hydraulic_trapezoid(project_id, {}, source),
        lambda source: service.monitoring_summary(project_id, source),
        lambda source: service.acceptance_summary(project_id, source),
        lambda source: service.investment(project_id, {}, source),
    ]
    for call in calls:
        with pytest.raises(CalculationError, match="source"):
            call("  ")
    with pytest.raises(CalculationError, match="source"):
        service.erosion(project_id, {}, None)  # type: ignore[arg-type]
    assert service.list_records(project_id) == []


def test_missing_negative_and_zero_denominator_parameters_do_not_save(
    service: CalculationService, project_id: str
) -> None:
    missing_earthwork = earthwork_values()
    missing_earthwork.pop("transfer_in")
    missing_erosion = {"area_hm2": 1, "background_modulus": 1, "disturbed_modulus": 2}
    calls = [
        lambda: service.earthwork(project_id, missing_earthwork, SOURCE),
        lambda: service.earthwork(project_id, {**earthwork_values(), "fill": -1}, SOURCE),
        lambda: service.erosion(project_id, missing_erosion, SOURCE),
        lambda: service.erosion(
            project_id,
            {"area_hm2": -1, "background_modulus": 1, "disturbed_modulus": 2, "years": 1},
            SOURCE,
        ),
        lambda: service.indicator(project_id, "control_ratio", {"allowable": 1}, 1, SOURCE),
        lambda: service.indicator(
            project_id, "control_degree", {"treated": 1, "eroded": 0}, 1, SOURCE
        ),
        lambda: service.measure(
            project_id, "planting", {"area_hm2": 1, "row_spacing": 0, "plant_spacing": 2}, SOURCE
        ),
        lambda: service.hydraulic_rational(
            project_id,
            {"runoff_coefficient": 0.5, "rainfall_mm_h": 20, "area_km2": -2},
            SOURCE,
        ),
        lambda: service.hydraulic_manning(
            project_id, {"roughness": 0, "area": 2, "hydraulic_radius": 1, "slope": 0.1}, SOURCE
        ),
        lambda: service.hydraulic_rational(
            project_id,
            {"runoff_coefficient": 1.1, "rainfall_mm_h": 20, "area_km2": 2},
            SOURCE,
        ),
        lambda: service.measure(
            project_id, "topsoil_stripping", {"area_hm2": 1, "thickness_m": 0}, SOURCE
        ),
        lambda: service.measure(
            project_id, "sediment_basin", {"length": 1, "width": 0, "depth": 1}, SOURCE
        ),
        lambda: service.measure(
            project_id, "slope_protection", {"length": 1, "slope_length": 0}, SOURCE
        ),
        lambda: service.investment(
            project_id,
            {"items": [], "independent_fee": 0, "contingency_rate": 5},
            SOURCE,
        ),
        lambda: service.investment(
            project_id,
            {
                "items": [{"name": "措施", "quantity": -1, "unit_price": 2, "category": "工程"}],
                "independent_fee": 0,
                "contingency_rate": 5,
                "compensation": 0,
            },
            SOURCE,
        ),
    ]
    for call in calls:
        with pytest.raises(CalculationError):
            call()
    assert service.list_records(project_id) == []


def test_list_records_and_confirm_enforce_review_state(
    db: Database, service: CalculationService, project_id: str
) -> None:
    first = service.earthwork(project_id, earthwork_values(), SOURCE)
    second = service.hydraulic_rational(
        project_id,
        {"runoff_coefficient": 0, "rainfall_mm_h": 50, "area_km2": 2},
        SOURCE,
    )
    records = service.list_records(project_id)
    assert [record["id"] for record in records] == [second["id"], first["id"]]

    failed_id = db.insert(
        "calculation_records",
        {
            "project_id": project_id,
            "module": "manual_review_test",
            "input_json": "{}",
            "result_json": "{}",
            "formula": "复核状态测试",
            "formula_version": "1.0",
            "sources_json": json.dumps([SOURCE], ensure_ascii=False),
            "status": "复核失败",
            "created_at": utc_now(),
        },
    )
    with pytest.raises(CalculationError, match="独立复核通过"):
        service.confirm(failed_id)
    assert db.get("calculation_records", failed_id)["review_status"] == "待人工确认"
    with pytest.raises(CalculationError, match="不存在"):
        service.confirm("missing-record")


def test_formula_scope_is_saved_with_each_record(
    service: CalculationService, project_id: str
) -> None:
    record = service.erosion(
        project_id,
        {"area_hm2": 1, "background_modulus": 100, "disturbed_modulus": 200, "years": 1},
        SOURCE,
    )
    assert "F=area_hm2/100" in record["formula"]
    assert "t/(km²·a)" in record["formula"]
    assert json.loads(record["sources_json"]) == [SOURCE]
    inputs = json.loads(record["input_json"])
    assert inputs["area_hm2"] == 1
    assert math.isclose(result_of(record)["additional_loss"], 1.0)
