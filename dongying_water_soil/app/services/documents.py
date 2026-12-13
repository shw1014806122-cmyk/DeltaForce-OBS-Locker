from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path

from app.database import Database, new_id, utc_now
from app.paths import ensure_data_layout


class DocumentService:
    def __init__(self, db: Database):
        self.db = db
        self.paths = ensure_data_layout()

    @staticmethod
    def sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        return digest.hexdigest()

    def import_file(self, project_id: str, source: str | Path, category: str, source_url: str = "") -> str:
        if not self.db.get("projects", project_id):
            raise ValueError("项目不存在")
        origin = Path(source).expanduser().resolve()
        if not origin.is_file():
            raise ValueError("请选择有效文件")
        folder = self.paths["projects"] / project_id / "originals"
        folder.mkdir(parents=True, exist_ok=True)
        checksum = self.sha256(origin)
        duplicate = self.db.one(
            "SELECT * FROM documents WHERE project_id = ? AND sha256 = ?", (project_id, checksum)
        )
        if duplicate:
            raise ValueError(f"相同文件已存在：{duplicate['name']}")
        stored = folder / f"{new_id()}_{origin.name}"
        shutil.copy2(origin, stored)
        stored.chmod(0o444)
        record_id = self.db.insert(
            "documents",
            {
                "project_id": project_id, "name": origin.name, "category": category,
                "original_path": str(origin), "stored_path": str(stored), "size": origin.stat().st_size,
                "sha256": checksum, "source_url": source_url, "uploaded_at": utc_now(),
            },
        )
        self.db.log("上传原始资料", f"{origin.name}；SHA-256 {checksum}", project_id)
        return record_id

    def recognize(self, document_id: str) -> dict[str, str]:
        document = self.db.get("documents", document_id)
        if not document:
            raise ValueError("资料不存在")
        path = Path(document["stored_path"])
        suffix = path.suffix.lower()
        try:
            text = self._extract(path, suffix)
            text = text.strip()
            if not text:
                raise ValueError("未提取到可用文字；扫描件需先进行人工核对或OCR")
            status = "待人工确认"
            note = f"本地提取{len(text)}个字符；提取结果未经人工确认，不代表内容真实或完整。"
            self.db.update(
                "documents", document_id,
                {"status": status, "recognition_text": text[:200000], "recognition_note": note},
            )
        except Exception as exc:
            status = "识别失败"
            note = str(exc)
            self.db.update(
                "documents", document_id,
                {"status": status, "recognition_text": "", "recognition_note": note},
            )
        self.db.log("本地资料识别", f"{document['name']}：{status}", document["project_id"])
        return {"status": status, "note": note}

    @staticmethod
    def _extract(path: Path, suffix: str) -> str:
        if suffix in {".txt", ".md", ".csv", ".json", ".geojson"}:
            return path.read_text(encoding="utf-8-sig", errors="replace")
        if suffix == ".docx":
            from docx import Document
            doc = Document(path)
            parts = [p.text for p in doc.paragraphs]
            for table in doc.tables:
                parts.extend(" | ".join(cell.text for cell in row.cells) for row in table.rows)
            return "\n".join(parts)
        if suffix == ".xlsx":
            from openpyxl import load_workbook
            workbook = load_workbook(path, read_only=True, data_only=True)
            parts = []
            for sheet in workbook.worksheets:
                parts.append(f"[{sheet.title}]")
                for row in sheet.iter_rows(values_only=True):
                    parts.append(" | ".join("" if value is None else str(value) for value in row))
            workbook.close()
            return "\n".join(parts)
        if suffix == ".pdf":
            from pypdf import PdfReader
            reader = PdfReader(path)
            return "\n".join(page.extract_text() or "" for page in reader.pages)
        raise ValueError(f"暂不支持{suffix or '该格式'}的本地文字提取；原文件已安全归档")

    def confirm(self, document_id: str, confirmed: bool = True) -> None:
        document = self.db.get("documents", document_id)
        if not document:
            raise ValueError("资料不存在")
        if confirmed and not document["recognition_text"]:
            raise ValueError("请先完成本地识别并核对提取内容")
        self.db.update(
            "documents", document_id,
            {"status": "已确认可用" if confirmed else "待人工确认", "recognition_note": document["recognition_note"]},
        )

    def verify_original(self, document_id: str) -> bool:
        document = self.db.get("documents", document_id)
        if not document:
            return False
        path = Path(document["stored_path"])
        return path.is_file() and self.sha256(path) == document["sha256"]

    def list(self, project_id: str) -> list[dict]:
        return self.db.all("SELECT * FROM documents WHERE project_id = ? ORDER BY uploaded_at DESC", (project_id,))
