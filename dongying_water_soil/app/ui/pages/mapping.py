from __future__ import annotations

import json

from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QTextEdit

from app.ui.widgets import Card, Page, Table, button, label, open_path


class MappingPage(Page):
    def __init__(self, context):
        super().__init__(context, "自动制图与现场采集", "读取真实WGS84 GeoJSON点、线、面并生成SVG空间数据检查图；不凭空生成边界、坐标、面积或尺寸。")
        card = Card("GIS空间数据工作台")
        toolbar = QHBoxLayout()
        choose = button("导入 GeoJSON", primary=True)
        choose.clicked.connect(self.import_geojson)
        export = button("导出所选数据的SVG检查图")
        export.clicked.connect(self.export_svg)
        self.export_button = export
        self.export_button.setEnabled(False)
        toolbar.addWidget(choose)
        toolbar.addWidget(export)
        toolbar.addStretch()
        card.layout.addLayout(toolbar)
        self.info_label = label("支持 FeatureCollection 中的 Point、LineString、Polygon、MultiPolygon；投影坐标须先转换为WGS84。", "Muted")
        card.layout.addWidget(self.info_label)
        self.features = Table(["序号", "名称", "几何类型", "属性"], stretch=3)
        card.layout.addWidget(self.features)
        self.layout.addWidget(card, 1)
        self.source_path = ""
        self.context.project_changed.connect(lambda _: self.reset())

    def reset(self) -> None:
        self.source_path = ""
        self.export_button.setEnabled(False)
        self.features.set_rows([])
        self.info_label.setText("导入后原件会复制到当前项目档案并计算SHA-256。")

    def refresh(self) -> None:
        if not self.context.current_project_id:
            self.reset()

    def import_geojson(self) -> None:
        try:
            project = self.context.require_project()
        except Exception as exc:
            self.error(exc)
            return
        path, _ = QFileDialog.getOpenFileName(self, "选择真实GIS交换文件", "", "GeoJSON (*.geojson *.json)")
        if not path:
            return
        try:
            document_id = self.context.documents.import_file(project["id"], path, "GIS空间数据")
            document = self.context.db.get("documents", document_id)
            info = self.context.gis.inspect(document["stored_path"])
            self.source_path = document["stored_path"]
            self.info_label.setText(f"要素 {info['feature_count']} 个；几何统计 {info['geometry_counts']}；WGS84范围 {info['bounds']}。未据此自动计算工程面积。")
            rows = []
            data = info["data"]
            for index, feature in enumerate(data["features"]):
                geometry = feature.get("geometry") or {}
                properties = feature.get("properties") or {}
                rows.append([index + 1, properties.get("name", "未命名"), geometry.get("type", "未知"), json.dumps(properties, ensure_ascii=False)])
            self.features.set_rows(rows)
            self.export_button.setEnabled(True)
            self.context.touch()
        except Exception as exc:
            self.error(exc)

    def export_svg(self) -> None:
        if not self.source_path:
            return
        target, _ = QFileDialog.getSaveFileName(self, "导出空间数据检查图", "空间数据检查图.svg", "SVG (*.svg)")
        if target:
            try:
                path = self.context.gis.export_svg(self.source_path, target)
                Page.info(self, f"已导出：{path}\n该图仅供数据检查，非测绘或正式报审图件。")
                open_path(str(path))
            except Exception as exc:
                self.error(exc)
