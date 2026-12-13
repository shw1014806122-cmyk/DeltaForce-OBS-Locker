from __future__ import annotations

import math
from pathlib import Path
from typing import Any


class CADService:
    """读取ASCII DXF组码，核验常见实体；不将控制点范围冒充测绘范围。"""

    UNIT_NAMES = {
        0: "未声明", 1: "英寸", 2: "英尺", 3: "英里", 4: "毫米", 5: "厘米",
        6: "米", 7: "千米", 8: "微英寸", 9: "密耳", 10: "码", 11: "埃",
        12: "纳米", 13: "微米", 14: "分米", 15: "十米", 16: "百米",
        17: "百万米", 18: "天文单位", 19: "光年", 20: "秒差距",
    }

    def inspect(self, path: str | Path) -> dict[str, Any]:
        source = Path(path)
        if source.suffix.lower() != ".dxf":
            raise ValueError("当前仅支持ASCII DXF；DWG、二进制DXF及其他CAD格式请先在CAD软件中另存为ASCII DXF")
        raw = source.read_bytes()
        if raw.startswith(b"AutoCAD Binary DXF"):
            raise ValueError("不支持二进制DXF，请另存为ASCII DXF")
        try:
            text = raw.decode("utf-8-sig")
            encoding = "UTF-8"
        except UnicodeDecodeError:
            try:
                text = raw.decode("gb18030")
                encoding = "GB18030"
            except UnicodeDecodeError as exc:
                raise ValueError("DXF文字编码无法识别，请另存为UTF-8或GB18030编码的ASCII DXF") from exc
        lines = text.splitlines()
        if not lines or len(lines) % 2:
            raise ValueError("DXF组码行数不完整，文件可能损坏或不是ASCII DXF")
        pairs: list[tuple[int, str, int]] = []
        for index in range(0, len(lines), 2):
            try:
                code = int(lines[index].strip())
            except ValueError as exc:
                raise ValueError(f"DXF第{index + 1}行不是有效组码") from exc
            pairs.append((code, lines[index + 1].strip(), index + 1))
        if not any(code == 0 and value.upper() == "EOF" for code, value, _ in pairs):
            raise ValueError("DXF缺少EOF结束标记")

        version = self._header_value(pairs, "$ACADVER", 1) or "未声明"
        unit_text = self._header_value(pairs, "$INSUNITS", 70)
        try:
            unit_code = int(unit_text) if unit_text is not None else 0
        except ValueError as exc:
            raise ValueError("DXF的$INSUNITS不是有效整数") from exc
        entities = self._entities(pairs)
        if entities is None:
            raise ValueError("DXF缺少ENTITIES实体段")

        points: list[tuple[float, float]] = []
        counts: dict[str, int] = {}
        layers: dict[str, int] = {}
        records: list[dict[str, Any]] = []
        warnings: list[str] = []
        checked_types = {"LINE", "LWPOLYLINE"}
        for entity in entities:
            kind = entity[0][1].upper()
            layer = self._first(entity, 8) or "0"
            counts[kind] = counts.get(kind, 0) + 1
            layers[layer] = layers.get(layer, 0) + 1
            coordinates = self._coordinates(entity, kind)
            points.extend(coordinates)
            records.append({"type": kind, "layer": layer, "coordinate_count": len(coordinates)})
        unchecked = sorted(set(counts) - checked_types - {"VERTEX", "SEQEND"})
        if unchecked:
            warnings.append("以下实体仅统计组码与控制点，未做完整语义校验：" + "、".join(unchecked))
        if unit_code == 0:
            warnings.append("绘图单位未声明；坐标范围不能解释为米、经纬度或工程尺寸")
        if not points:
            warnings.append("未读取到实体控制点，不能生成坐标范围")
        bounds = None
        if points:
            xs, ys = zip(*points)
            bounds = [min(xs), min(ys), max(xs), max(ys)]
        return {
            "format": "ASCII DXF", "encoding": encoding, "version": version,
            "unit_code": unit_code, "unit_name": self.UNIT_NAMES.get(unit_code, f"未知代码{unit_code}"),
            "entity_count": len(entities), "entity_counts": counts, "layers": layers,
            "coordinate_bounds": bounds, "entities": records, "warnings": warnings,
        }

    @staticmethod
    def _header_value(pairs: list[tuple[int, str, int]], name: str, value_code: int) -> str | None:
        for index, (code, value, _) in enumerate(pairs):
            if code == 9 and value.upper() == name:
                for next_code, next_value, _ in pairs[index + 1:]:
                    if next_code in {0, 9}:
                        break
                    if next_code == value_code:
                        return next_value
        return None

    @staticmethod
    def _entities(pairs: list[tuple[int, str, int]]) -> list[list[tuple[int, str, int]]] | None:
        entities: list[list[tuple[int, str, int]]] = []
        in_entities = False
        found = False
        current: list[tuple[int, str, int]] | None = None
        for index, (code, value, line) in enumerate(pairs):
            upper = value.upper()
            if code == 0 and upper == "SECTION":
                next_pair = pairs[index + 1] if index + 1 < len(pairs) else None
                in_entities = bool(next_pair and next_pair[0] == 2 and next_pair[1].upper() == "ENTITIES")
                found = found or in_entities
                current = None
                continue
            if not in_entities:
                continue
            if code == 0 and upper == "ENDSEC":
                if current:
                    entities.append(current)
                break
            if code == 0:
                if current:
                    entities.append(current)
                current = [(code, value, line)]
            elif current is not None:
                current.append((code, value, line))
        return entities if found else None

    @staticmethod
    def _first(entity: list[tuple[int, str, int]], code: int) -> str | None:
        return next((value for item_code, value, _ in entity if item_code == code), None)

    @staticmethod
    def _number(value: str, line: int, label: str) -> float:
        try:
            number = float(value)
        except ValueError as exc:
            raise ValueError(f"DXF第{line}行附近的{label}不是数字") from exc
        if not math.isfinite(number):
            raise ValueError(f"DXF第{line}行附近的{label}不是有限数值")
        return number

    def _coordinates(self, entity: list[tuple[int, str, int]], kind: str) -> list[tuple[float, float]]:
        if kind == "LINE":
            values = {code: self._first(entity, code) for code in (10, 20, 11, 21)}
            if any(value is None for value in values.values()):
                raise ValueError(f"DXF第{entity[0][2]}行的LINE缺少起点或终点坐标")
            return [
                (self._number(values[10] or "", entity[0][2], "LINE X"), self._number(values[20] or "", entity[0][2], "LINE Y")),
                (self._number(values[11] or "", entity[0][2], "LINE终点X"), self._number(values[21] or "", entity[0][2], "LINE终点Y")),
            ]
        if kind == "LWPOLYLINE":
            xs = [(value, line) for code, value, line in entity if code == 10]
            ys = [(value, line) for code, value, line in entity if code == 20]
            declared_text = self._first(entity, 90)
            if declared_text is None or len(xs) != len(ys) or len(xs) < 2:
                raise ValueError(f"DXF第{entity[0][2]}行的LWPOLYLINE缺少顶点数或XY坐标不成对")
            try:
                declared = int(declared_text)
            except ValueError as exc:
                raise ValueError(f"DXF第{entity[0][2]}行的LWPOLYLINE顶点数不是整数") from exc
            if declared != len(xs):
                raise ValueError(f"DXF第{entity[0][2]}行的LWPOLYLINE声明{declared}个顶点，实际读取{len(xs)}个")
            return [
                (self._number(x, x_line, "多段线X"), self._number(y, y_line, "多段线Y"))
                for (x, x_line), (y, y_line) in zip(xs, ys)
            ]
        xs = [(value, line) for code, value, line in entity if code == 10]
        ys = [(value, line) for code, value, line in entity if code == 20]
        if len(xs) != len(ys):
            raise ValueError(f"DXF第{entity[0][2]}行的{kind}控制点XY坐标不成对")
        return [
            (self._number(x, x_line, "控制点X"), self._number(y, y_line, "控制点Y"))
            for (x, x_line), (y, y_line) in zip(xs, ys)
        ]
