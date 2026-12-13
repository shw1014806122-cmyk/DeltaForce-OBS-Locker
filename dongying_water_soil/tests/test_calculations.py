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
