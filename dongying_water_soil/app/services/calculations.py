from __future__ import annotations

import json
import math
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from fractions import Fraction
from typing import Any

from app.database import Database, utc_now


class CalculationError(ValueError):
    """计算参数、数据口径或记录状态不符合要求。"""


class CalculationService:
    """仅执行有来源的确定性工程计算，不调用 AI 或推测缺失参数。"""

    FORMULA_VERSION = "1.0"
    ABS_TOLERANCE = Decimal("1e-9")
    REL_TOLERANCE = Decimal("1e-9")
    EARTHWORK_KEYS = (
        "excavation", "fill", "borrow", "discard", "transfer_in",
        "transfer_out", "topsoil_strip", "topsoil_reuse",
    )
    LAND_KEYS = ("total_area", "permanent_area", "temporary_area", "disturbed_area")

    def __init__(self, db: Database):
        self.db = db

    def list_records(self, project_id: str) -> list[dict[str, Any]]:
        project_id = self._identifier(project_id, "project_id")
        return self.db.all(
            "SELECT * FROM calculation_records WHERE project_id = ? "
            "ORDER BY created_at DESC, rowid DESC",
            (project_id,),
        )

    def confirm(self, record_id: str) -> dict[str, Any]:
        record_id = self._identifier(record_id, "record_id")
        record = self.db.get("calculation_records", record_id)
        if not record:
            raise CalculationError("计算记录不存在")
        if record["status"] != "独立复核通过":
            raise CalculationError("只有独立复核通过的计算记录才能人工确认")
        self.db.update("calculation_records", record_id, {"review_status": "人工已确认"})
        return self._saved_record(record_id)

    def land_summary(self, project_id: str, source: str) -> dict[str, Any]:
        source = self._prepare(project_id, source)
        rows = self.db.all(
            "SELECT * FROM engineering_units WHERE project_id = ? AND confirmed = 1 "
            "ORDER BY created_at, id",
            (project_id,),
        )
        if not rows:
            raise CalculationError("没有已确认的工程单元，不能汇总占地")

        units: list[dict[str, Any]] = []
        for row in rows:
            areas = self._numbers(row, self.LAND_KEYS, context=f"工程单元 {row['name']}")
            units.append({"id": row["id"], "name": row["name"], **areas})

        totals = {
            short: sum((unit[database_key] for unit in units), Decimal(0))
            for short, database_key in zip(
                ("total", "permanent", "temporary", "disturbed"), self.LAND_KEYS
            )
        }
        warnings = []
        for unit in units:
            split = unit["permanent_area"] + unit["temporary_area"]
            if unit["total_area"] != split:
                warnings.append(
                    f"工程单元“{unit['name']}”总面积 {unit['total_area']} hm² "
                    f"与永久、临时面积之和 {split} hm² 不一致。"
                )
        independent = {
            short: math.fsum(float(unit[key]) for unit in reversed(units))
            for short, key in zip(
                ("total", "permanent", "temporary", "disturbed"), self.LAND_KEYS
            )
        }
        result: dict[str, Any] = {**totals, "unit_count": len(units), "warnings": warnings}
        return self._record(
            project_id, "land_summary", {"confirmed_units": units}, result, source,
            "仅汇总 confirmed=1 的工程单元；total/permanent/temporary/disturbed 分别为 "
            "total_area/permanent_area/temporary_area/disturbed_area 之和，单位均为 hm²；"
            "总面积与永久、临时拆分不一致时保留结果并列出警告。",
            independent,
        )

    def earthwork(
        self, project_id: str, values: Mapping[str, Any], source: str
    ) -> dict[str, Any]:
        source = self._prepare(project_id, source)
        data = self._numbers(values, self.EARTHWORK_KEYS)
        supply = data["excavation"] + data["borrow"] + data["transfer_in"]
        demand = data["fill"] + data["discard"] + data["transfer_out"]
        difference = supply - demand
        result = {
            "supply": supply,
            "demand": demand,
            "difference": difference,
            "balanced": difference == 0,
            "topsoil_sufficient": data["topsoil_strip"] >= data["topsoil_reuse"],
        }
        numbers = {key: float(value) for key, value in data.items()}
        supply_check = math.fsum(
            [numbers["transfer_in"], numbers["excavation"], numbers["borrow"]]
        )
        demand_check = math.fsum(
            [numbers["transfer_out"], numbers["fill"], numbers["discard"]]
        )
        independent = {
            "supply": supply_check,
            "demand": demand_check,
            "difference": supply_check - demand_check,
        }
        return self._record(
            project_id, "earthwork", data, result, source,
            "来源=excavation+borrow+transfer_in，去向=fill+discard+transfer_out，"
            "差额=来源-去向；balanced 表示差额为 0，topsoil_sufficient 表示 "
            "topsoil_strip>=topsoil_reuse；体积单位均为 m³。",
            independent,
        )

    def erosion(
        self, project_id: str, values: Mapping[str, Any], source: str
    ) -> dict[str, Any]:
        source = self._prepare(project_id, source)
        data = self._numbers(
            values, ("area_hm2", "background_modulus", "disturbed_modulus", "years")
        )
        area_km2 = data["area_hm2"] / Decimal(100)
        background = area_km2 * data["background_modulus"] * data["years"]
        disturbed = area_km2 * data["disturbed_modulus"] * data["years"]
        result = {
            "area_km2": area_km2,
            "background_loss": background,
            "disturbed_loss": disturbed,
            "additional_loss": disturbed - background,
        }
        area_check = float(data["area_hm2"]) / 100.0
        background_check = (
            float(data["background_modulus"]) * float(data["years"]) * area_check
        )
        disturbed_check = (
            float(data["disturbed_modulus"]) * float(data["years"]) * area_check
        )
        independent = {
            "area_km2": area_check,
            "background_loss": background_check,
            "disturbed_loss": disturbed_check,
            "additional_loss": math.fsum([disturbed_check, -background_check]),
        }
        return self._record(
            project_id, "erosion", data, result, source,
            "W=F×M×T；F=area_hm2/100，单位 km²；M 为背景或扰动侵蚀模数，"
            "单位 t/(km²·a)；T=years，单位 a；W 为流失量 t，新增流失量=扰动后-原地貌。",
            independent,
        )

    def indicator(
        self,
        project_id: str,
        indicator_key: str,
        values: Mapping[str, Any],
        target: Any,
        source: str,
    ) -> dict[str, Any]:
        source = self._prepare(project_id, source)
        specifications = {
            "control_degree": (
                "treated", "eroded", "%", Decimal(100),
                "水土流失治理度=treated/eroded×100%；treated 为治理达标面积，eroded 为水土流失总面积。",
            ),
            "control_ratio": (
                "allowable", "after", "ratio", Decimal(1),
                "土壤流失控制比=allowable/after；allowable 为容许土壤流失量，after 为治理后土壤流失量，口径须一致。",
            ),
            "residue_protection": (
                "protected", "total", "%", Decimal(100),
                "渣土防护率=protected/total×100%；protected 为实际挡护渣土量，total 为永久弃渣和临时堆土总量。",
            ),
            "topsoil_protection": (
                "protected", "total", "%", Decimal(100),
                "表土保护率=protected/total×100%；protected 为实际保护表土量，total 为可剥离表土总量。",
            ),
            "vegetation_recovery": (
                "recovered", "recoverable", "%", Decimal(100),
                "林草植被恢复率=recovered/recoverable×100%；两者分别为已恢复和可恢复林草植被面积。",
            ),
            "vegetation_coverage": (
                "vegetation", "total_area", "%", Decimal(100),
                "林草覆盖率=vegetation/total_area×100%；vegetation 为林草植被面积，total_area 为项目建设区面积。",
            ),
        }
        if indicator_key not in specifications:
            raise CalculationError(f"不支持的防治指标：{indicator_key}")
        numerator_key, denominator_key, unit, scale, formula = specifications[indicator_key]
        data = self._numbers(values, (numerator_key, denominator_key))
        if data[denominator_key] == 0:
            raise CalculationError(f"{denominator_key} 必须大于 0")
        target_value = self._number({"target": target}, "target")
        value = data[numerator_key] / data[denominator_key] * scale
        result = {
            "indicator_key": indicator_key,
            "value": value,
            "unit": unit,
            "target": target_value,
            "meets_target": value >= target_value,
        }
        independent = {
            "value": float(data[numerator_key]) / float(data[denominator_key]) * float(scale)
        }
        return self._record(
            project_id, "indicator",
            {"indicator_key": indicator_key, "values": data, "target": target_value},
            result, source, formula + " value>=target 时判定达标；同名面积或数量必须采用同一统计口径。",
            independent,
        )

    def measure(
        self, project_id: str, kind: str, values: Mapping[str, Any], source: str
    ) -> dict[str, Any]:
        source = self._prepare(project_id, source)
        if kind == "drainage_ditch":
            data = self._numbers(values, ("length", "bottom", "side_slope", "height"))
            quantity = (
                data["length"]
                * (data["bottom"] + data["side_slope"] * data["height"])
                * data["height"]
            )
            check = (
                float(data["height"])
                * float(data["length"])
                * (float(data["bottom"]) + float(data["side_slope"]) * float(data["height"]))
            )
            unit = "m³"
            formula = (
                "排水沟梯形断面体积=length×(bottom+side_slope×height)×height；"
                "length、bottom、height 单位为 m，side_slope 为边坡系数，结果为 m³。"
            )
        elif kind == "land_treatment":
            data = self._numbers(values, ("area_hm2",))
            quantity = data["area_hm2"]
            check = float(data["area_hm2"])
            unit = "hm²"
            formula = "土地整治面积 quantity=area_hm2；按设计整治范围净面积计，单位 hm²。"
        elif kind == "planting":
            data = self._numbers(values, ("area_hm2", "row_spacing", "plant_spacing"))
            if data["row_spacing"] == 0 or data["plant_spacing"] == 0:
                raise CalculationError("row_spacing 和 plant_spacing 必须大于 0")
            exact = (
                data["area_hm2"] * Decimal(10000)
                / (data["row_spacing"] * data["plant_spacing"])
            )
            quantity = int(exact.to_integral_value(rounding=ROUND_CEILING))
            fraction = (
                Fraction(data["area_hm2"]) * 10000
                / (Fraction(data["row_spacing"]) * Fraction(data["plant_spacing"]))
            )
            check = -(-fraction.numerator // fraction.denominator)
            unit = "株"
            formula = (
                "栽植株数=ceil(area_hm2×10000/(row_spacing×plant_spacing))；"
                "株行距单位为 m，结果向上取整为株，不扣除非栽植空地。"
            )
        elif kind == "seeding":
            data = self._numbers(values, ("area_hm2", "rate_kg_hm2"))
            quantity = data["area_hm2"] * data["rate_kg_hm2"]
            check = float(data["rate_kg_hm2"]) * float(data["area_hm2"])
            unit = "kg"
            formula = "播种量=area_hm2×rate_kg_hm2；面积单位 hm²，播种定额单位 kg/hm²，结果 kg。"
        elif kind == "temporary_cover":
            data = self._numbers(values, ("length", "width"))
            quantity = data["length"] * data["width"]
            check = float(data["width"]) * float(data["length"])
            unit = "m²"
            formula = "临时覆盖面积=length×width；长度和宽度单位 m，结果为 m²。"
        else:
            raise CalculationError(f"不支持的措施类型：{kind}")
        return self._record(
            project_id, "measure", {"kind": kind, "values": data},
            {"kind": kind, "quantity": quantity, "unit": unit}, source, formula,
            {"quantity": check},
        )

    def hydraulic_rational(
        self, project_id: str, values: Mapping[str, Any], source: str
    ) -> dict[str, Any]:
        source = self._prepare(project_id, source)
        data = self._numbers(values, ("runoff_coefficient", "rainfall_mm_h", "area_km2"))
        flow = (
            Decimal("0.278") * data["runoff_coefficient"]
            * data["rainfall_mm_h"] * data["area_km2"]
        )
        check = (
            float(data["area_km2"]) * float(data["rainfall_mm_h"])
            * float(data["runoff_coefficient"]) * 0.278
        )
        return self._record(
            project_id, "hydraulic_rational", data,
            {"flow_m3_s": flow, "unit": "m³/s"}, source,
            "推理公式 Q=0.278×runoff_coefficient×rainfall_mm_h×area_km2；"
            "径流系数无量纲，降雨强度单位 mm/h，汇水面积单位 km²，Q 单位 m³/s。",
            {"flow_m3_s": check},
        )

    def hydraulic_manning(
        self, project_id: str, values: Mapping[str, Any], source: str
    ) -> dict[str, Any]:
        source = self._prepare(project_id, source)
        data = self._numbers(values, ("roughness", "area", "hydraulic_radius", "slope"))
        if data["roughness"] == 0:
            raise CalculationError("roughness 必须大于 0")
        exponent = Decimal(2) / Decimal(3)
        flow = (
            (Decimal(1) / data["roughness"]) * data["area"]
            * (data["hydraulic_radius"] ** exponent) * data["slope"].sqrt()
        )
        check = (
            math.pow(float(data["hydraulic_radius"]), 2.0 / 3.0)
            * math.sqrt(float(data["slope"]))
            * float(data["area"]) / float(data["roughness"])
        )
        return self._record(
            project_id, "hydraulic_manning", data,
            {"flow_m3_s": flow, "unit": "m³/s"}, source,
            "曼宁公式 Q=(1/roughness)×area×hydraulic_radius^(2/3)×slope^0.5；"
            "roughness 为糙率 n，area 为过水断面面积 m²，hydraulic_radius 为水力半径 m，"
            "slope 为无量纲坡降，Q 单位 m³/s。",
            {"flow_m3_s": check},
        )

    def investment(
        self, project_id: str, values: Mapping[str, Any], source: str
    ) -> dict[str, Any]:
        source = self._prepare(project_id, source)
        self._mapping(values)
        raw_items = values.get("items")
        if not isinstance(raw_items, (list, tuple)):
            raise CalculationError("items 必须提供且为分项列表")
        items: list[dict[str, Any]] = []
        for index, raw_item in enumerate(raw_items, start=1):
            self._mapping(raw_item, context=f"items[{index}]")
            name = self._text(raw_item.get("name"), f"items[{index}].name")
            category = self._text(raw_item.get("category"), f"items[{index}].category")
            quantity = self._number(raw_item, "quantity", context=f"items[{index}]")
            unit_price = self._number(raw_item, "unit_price", context=f"items[{index}]")
            items.append({
                "name": name,
                "category": category,
                "quantity": quantity,
                "unit_price": unit_price,
                "source": self._text(raw_item.get("source", source), f"items[{index}].source"),
                "amount": quantity * unit_price,
            })
        independent_fee = self._number(values, "independent_fee")
        contingency_rate = self._number(values, "contingency_rate")
        compensation = self._number(values, "compensation")
        subtotal = sum((item["amount"] for item in items), Decimal(0))
        direct_cost = subtotal + independent_fee
        contingency = direct_cost * contingency_rate / Decimal(100)
        total = direct_cost + contingency + compensation
        result = {
            "items": items,
            "items_subtotal": subtotal,
            "independent_fee": independent_fee,
            "direct_cost": direct_cost,
            "contingency": contingency,
            "compensation": compensation,
            "total": total,
        }
        amount_checks = [
            float(item["quantity"]) * float(item["unit_price"]) for item in items
        ]
        subtotal_check = math.fsum(reversed(amount_checks))
        direct_check = math.fsum([subtotal_check, float(independent_fee)])
        contingency_check = direct_check * float(contingency_rate) / 100.0
        independent = {
            "items": [{"amount": amount} for amount in amount_checks],
            "items_subtotal": subtotal_check,
            "direct_cost": direct_check,
            "contingency": contingency_check,
            "total": math.fsum([direct_check, contingency_check, float(compensation)]),
        }
        return self._record(
            project_id, "investment",
            {
                "items": items,
                "independent_fee": independent_fee,
                "contingency_rate": contingency_rate,
                "compensation": compensation,
            },
            result, source,
            "分项金额=quantity×unit_price；直接费=Σ分项金额+independent_fee；"
            "预备费=直接费×contingency_rate/100；总投资=直接费+预备费+compensation。"
            "补偿费不计入预备费基数，金额单位与输入单价口径一致。",
            independent,
        )

    def _prepare(self, project_id: str, source: str) -> str:
        source = self._text(source, "source")
        project_id = self._identifier(project_id, "project_id")
        if not self.db.get("projects", project_id):
            raise CalculationError("项目不存在")
        return source

    @staticmethod
    def _identifier(value: Any, name: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise CalculationError(f"{name} 必须提供")
        return value.strip()

    @staticmethod
    def _text(value: Any, name: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise CalculationError(f"{name} 不能为空")
        return value.strip()

    @staticmethod
    def _mapping(values: Any, context: str = "计算") -> Mapping[str, Any]:
        if not isinstance(values, Mapping):
            raise CalculationError(f"{context}参数必须为键值映射")
        return values

    def _numbers(
        self, values: Any, keys: tuple[str, ...], context: str = "计算"
    ) -> dict[str, Decimal]:
        values = self._mapping(values, context)
        return {key: self._number(values, key, context=context) for key in keys}

    @staticmethod
    def _number(values: Mapping[str, Any], key: str, context: str = "计算") -> Decimal:
        if key not in values or values[key] is None:
            raise CalculationError(f"{context}缺少必要参数 {key}")
        raw = values[key]
        if isinstance(raw, bool) or (isinstance(raw, str) and not raw.strip()):
            raise CalculationError(f"{context}参数 {key} 必须为有效非负数")
        try:
            value = Decimal(str(raw).strip() if isinstance(raw, str) else str(raw))
        except (InvalidOperation, ValueError):
            raise CalculationError(f"{context}参数 {key} 必须为有效非负数") from None
        if not value.is_finite() or value < 0:
            raise CalculationError(f"{context}参数 {key} 必须为非负有限数")
        return value

    @classmethod
    def _review(cls, primary: Any, independent: Any) -> bool:
        if isinstance(independent, Mapping):
            return isinstance(primary, Mapping) and all(
                key in primary and cls._review(primary[key], value)
                for key, value in independent.items()
            )
        if isinstance(independent, (list, tuple)):
            return (
                isinstance(primary, (list, tuple))
                and len(primary) == len(independent)
                and all(cls._review(a, b) for a, b in zip(primary, independent))
            )
        if isinstance(independent, bool):
            return primary is independent
        if isinstance(independent, (int, float, Decimal)):
            try:
                left = Decimal(str(primary))
                right = Decimal(str(independent))
            except (InvalidOperation, ValueError):
                return False
            if not left.is_finite() or not right.is_finite():
                return False
            tolerance = max(
                cls.ABS_TOLERANCE,
                cls.REL_TOLERANCE * max(abs(left), abs(right)),
            )
            return abs(left - right) <= tolerance
        return primary == independent

    def _record(
        self,
        project_id: str,
        module: str,
        inputs: Any,
        result: Any,
        source: str,
        formula: str,
        independent: Any,
    ) -> dict[str, Any]:
        status = "独立复核通过" if self._review(result, independent) else "复核失败"
        record_id = self.db.insert(
            "calculation_records",
            {
                "project_id": project_id,
                "module": module,
                "input_json": self._json(inputs),
                "result_json": self._json(result),
                "formula": formula,
                "formula_version": self.FORMULA_VERSION,
                "sources_json": self._json([source]),
                "status": status,
                "review_status": "待人工确认",
                "created_at": utc_now(),
            },
        )
        return self._saved_record(record_id)

    def _saved_record(self, record_id: str) -> dict[str, Any]:
        record = self.db.get("calculation_records", record_id)
        if not record:
            raise CalculationError("计算记录保存后读取失败")
        return record

    @classmethod
    def _json(cls, value: Any) -> str:
        return json.dumps(cls._json_value(value), ensure_ascii=False, allow_nan=False)

    @classmethod
    def _json_value(cls, value: Any) -> Any:
        if isinstance(value, Decimal):
            if value == value.to_integral_value():
                return int(value)
            return float(value)
        if isinstance(value, Mapping):
            return {str(key): cls._json_value(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [cls._json_value(item) for item in value]
        return value
