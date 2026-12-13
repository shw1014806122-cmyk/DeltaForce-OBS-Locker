from __future__ import annotations

from typing import Any

from app.database import Database, utc_now


class KnowledgeService:
    def __init__(self, db: Database):
        self.db = db

    def list(self) -> list[dict[str, Any]]:
        return self.db.all("SELECT * FROM knowledge_entries ORDER BY category, title")

    def add(self, values: dict[str, Any]) -> str:
        record = {key: str(values.get(key) or "").strip() for key in (
            "category", "title", "content", "number", "issuer", "publish_date",
            "effective_date", "status", "region", "source_url",
        )}
        if not record["title"] or not record["content"] or not record["source_url"]:
            raise ValueError("标题、内容和来源地址均为必填")
        return self.db.insert("knowledge_entries", {**record, "verified_at": utc_now()})

    def search(
        self,
        keyword: str = "",
        category: str = "",
        status: str = "",
        region: str = "",
    ) -> list[dict[str, Any]]:
        tokens = keyword.casefold().split()
        results = []
        for entry in self.list():
            if category and entry["category"] != category:
                continue
            if status and entry["status"] != status:
                continue
            if region and entry["region"] != region:
                continue
            searchable = " ".join(str(entry.get(key) or "") for key in (
                "category", "title", "content", "number", "issuer", "region", "source_url",
            )).casefold()
            if not all(token in searchable for token in tokens):
                continue
            results.append(entry)
        return results
