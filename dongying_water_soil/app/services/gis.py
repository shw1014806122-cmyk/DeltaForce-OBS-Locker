from __future__ import annotations

import json
import math
from html import escape
from pathlib import Path
from typing import Any


class GISService:
    def inspect(self, path: str | Path) -> dict[str, Any]:
        source = Path(path)
        data = json.loads(source.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or data.get("type") != "FeatureCollection" or not isinstance(data.get("features"), list):
            raise ValueError("仅支持标准GeoJSON FeatureCollection")
        points: list[tuple[float, float]] = []
        counts: dict[str, int] = {}
        for index, feature in enumerate(data["features"], 1):
            if not isinstance(feature, dict) or feature.get("type") != "Feature":
                raise ValueError(f"第{index}个要素不是标准GeoJSON Feature")
            geometry = feature.get("geometry")
            if not isinstance(geometry, dict):
                raise ValueError(f"第{index}个要素缺少几何对象")
            kind = geometry.get("type")
            coordinates = geometry.get("coordinates")
            geometry_points = self._geometry_points(kind, coordinates, index)
            counts[kind] = counts.get(kind, 0) + 1
            points.extend(geometry_points)
        if not points:
            raise ValueError("GeoJSON中没有可用坐标")
        xs, ys = zip(*points)
        if min(xs) < -180 or max(xs) > 180 or min(ys) < -90 or max(ys) > 90:
            raise ValueError("当前制图检查仅接受WGS84经纬度GeoJSON；投影坐标请先转换")
        return {
            "feature_count": len(data["features"]), "geometry_counts": counts,
            "bounds": [min(xs), min(ys), max(xs), max(ys)], "data": data,
        }

    @classmethod
    def _geometry_points(cls, kind: Any, coordinates: Any, index: int) -> list[tuple[float, float]]:
        supported = {"Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon"}
        if not isinstance(kind, str) or kind not in supported:
            raise ValueError(f"第{index}个要素的几何类型{kind or '为空'}不受支持；GeometryCollection请先拆分")

        def positions(value: Any) -> list[list[float]]:
            if not isinstance(value, list):
                raise ValueError(f"第{index}个{kind}要素坐标结构无效")
            return list(value)

        def position(value: Any) -> tuple[float, float]:
            if not isinstance(value, list) or len(value) < 2:
                raise ValueError(f"第{index}个{kind}要素存在无效坐标位置")
            if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in value):
                raise ValueError(f"第{index}个{kind}要素坐标必须为有限数值")
            return float(value[0]), float(value[1])

        def line(value: Any, closed: bool = False) -> list[tuple[float, float]]:
            result = [position(point) for point in positions(value)]
            minimum = 4 if closed else 2
            if len(result) < minimum:
                raise ValueError(f"第{index}个{kind}要素的坐标点不足{minimum}个")
            if closed and result[0] != result[-1]:
                raise ValueError(f"第{index}个{kind}要素的线性环未闭合")
            return result

        if kind == "Point":
            return [position(coordinates)]
        if kind == "MultiPoint":
            result = [position(point) for point in positions(coordinates)]
            if not result:
                raise ValueError(f"第{index}个MultiPoint要素为空")
            return result
        if kind == "LineString":
            return line(coordinates)
        if kind == "MultiLineString":
            lines = positions(coordinates)
            if not lines:
                raise ValueError(f"第{index}个MultiLineString要素为空")
            return [point for item in lines for point in line(item)]
        polygons = positions(coordinates)
        if kind == "Polygon":
            polygons = [polygons]
        if not polygons:
            raise ValueError(f"第{index}个{kind}要素为空")
        result = []
        for polygon in polygons:
            rings = positions(polygon)
            if not rings:
                raise ValueError(f"第{index}个{kind}要素缺少线性环")
            for ring in rings:
                result.extend(line(ring, closed=True))
        return result

    def export_svg(self, source: str | Path, destination: str | Path, title: str = "工程空间数据检查图") -> Path:
        info = self.inspect(source)
        data = info["data"]
        min_x, min_y, max_x, max_y = info["bounds"]
        width, height = 1000, 720
        map_left, map_top, map_width, map_height = 65, 90, 870, 540
        span_x = max(max_x - min_x, 1e-9)
        span_y = max(max_y - min_y, 1e-9)
        scale = min(map_width / span_x, map_height / span_y)
        offset_x = map_left + (map_width - span_x * scale) / 2
        offset_y = map_top + (map_height - span_y * scale) / 2

        def project(point: list[float]) -> tuple[float, float]:
            return offset_x + (point[0] - min_x) * scale, offset_y + map_height - (point[1] - min_y) * scale

        def path_data(coordinates: list) -> str:
            commands = []
            for ring in coordinates:
                projected = [project(point) for point in ring]
                if projected:
                    commands.append("M" + " L".join(f"{x:.2f},{y:.2f}" for x, y in projected) + " Z")
            return " ".join(commands)

        colors = ["#137C8B", "#D9903D", "#4C956C", "#8C5B7A", "#C65D4B"]
        shapes = []
        for index, feature in enumerate(data["features"]):
            geometry = feature.get("geometry") or {}
            kind = geometry.get("type")
            coordinates = geometry.get("coordinates", [])
            color = colors[index % len(colors)]
            name = escape(str((feature.get("properties") or {}).get("name", f"要素{index + 1}")))
            if kind == "Polygon":
                shapes.append(f'<path d="{path_data(coordinates)}" fill="{color}33" fill-rule="evenodd" stroke="{color}" stroke-width="2"><title>{name}</title></path>')
            elif kind == "MultiPolygon":
                for polygon in coordinates:
                    shapes.append(f'<path d="{path_data(polygon)}" fill="{color}33" fill-rule="evenodd" stroke="{color}" stroke-width="2"><title>{name}</title></path>')
            elif kind in {"LineString", "MultiLineString"}:
                lines = [coordinates] if kind == "LineString" else coordinates
                for line in lines:
                    points = [project(point) for point in line]
                    polyline = " ".join(f"{x:.2f},{y:.2f}" for x, y in points)
                    shapes.append(f'<polyline points="{polyline}" fill="none" stroke="{color}" stroke-width="3"><title>{name}</title></polyline>')
            elif kind in {"Point", "MultiPoint"}:
                points = [coordinates] if kind == "Point" else coordinates
                for point in points:
                    x, y = project(point)
                    shapes.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="6" fill="{color}"><title>{name}</title></circle>')
        bounds_text = f"WGS84坐标范围：{min_x:.7f}, {min_y:.7f} — {max_x:.7f}, {max_y:.7f}"
        svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">
<rect width="100%" height="100%" fill="#F7F8F5"/>
<rect x="24" y="24" width="952" height="672" fill="#FFFFFF" stroke="#174A5B" stroke-width="2"/>
<text x="500" y="58" text-anchor="middle" font-family="PingFang SC, sans-serif" font-size="24" font-weight="600" fill="#173E47">{escape(title)}</text>
<rect x="{map_left}" y="{map_top}" width="{map_width}" height="{map_height}" fill="#F3F6F4" stroke="#B8C7C5"/>
{''.join(shapes)}
<path d="M915,82 L915,45 M915,45 L907,60 M915,45 L923,60" stroke="#173E47" stroke-width="2" fill="none"/><text x="915" y="38" text-anchor="middle" font-size="16" fill="#173E47">N</text>
<text x="65" y="658" font-family="PingFang SC, sans-serif" font-size="13" fill="#425B60">{escape(bounds_text)}</text>
<text x="65" y="680" font-family="PingFang SC, sans-serif" font-size="12" fill="#8A5A2B">按原始GeoJSON经纬度等比例展绘，仅供空间数据检查；非测绘成果，面积、比例尺及工程尺寸须由GIS/CAD专业软件复核。</text>
</svg>'''
        target = Path(destination)
        if target.suffix.lower() != ".svg":
            target = target.with_suffix(".svg")
        target.write_text(svg, encoding="utf-8")
        return target
