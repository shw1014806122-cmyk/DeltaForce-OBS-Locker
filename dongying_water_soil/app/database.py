from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

SCHEMA = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    client TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    region TEXT NOT NULL DEFAULT '东营市',
    longitude REAL,
    latitude REAL,
    project_type TEXT NOT NULL DEFAULT '油田井场工程',
    nature TEXT NOT NULL DEFAULT '新建',
    scale TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    start_date TEXT NOT NULL DEFAULT '',
    end_date TEXT NOT NULL DEFAULT '',
    contact TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT '新建',
    deliverable_type TEXT NOT NULL DEFAULT '待诊断',
    manager TEXT NOT NULL DEFAULT '',
    reviewer TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    land_area REAL,
    earthwork_volume REAL,
    is_sample INTEGER NOT NULL DEFAULT 0,
    source_url TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS businesses (
    project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
    contract_amount REAL NOT NULL DEFAULT 0,
    quoted_amount REAL NOT NULL DEFAULT 0,
    service_scope TEXT NOT NULL DEFAULT '',
    deadline TEXT NOT NULL DEFAULT '',
    external_review_cost REAL NOT NULL DEFAULT 0,
    ai_cost REAL NOT NULL DEFAULT 0,
    revision_count INTEGER NOT NULL DEFAULT 0,
    settlement_amount REAL NOT NULL DEFAULT 0,
    invoice_status TEXT NOT NULL DEFAULT '未开票',
    received_amount REAL NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    original_path TEXT NOT NULL,
    stored_path TEXT NOT NULL,
    size INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT '已上传',
    recognition_text TEXT NOT NULL DEFAULT '',
    recognition_note TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    uploaded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS engineering_units (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    unit_type TEXT NOT NULL,
    data_stage TEXT NOT NULL DEFAULT '设计',
    total_area REAL,
    permanent_area REAL,
    temporary_area REAL,
    disturbed_area REAL,
    land_type TEXT NOT NULL DEFAULT '',
    excavation REAL,
    fill REAL,
    borrow REAL,
    discard REAL,
    transfer_in REAL,
    transfer_out REAL,
    topsoil_strip REAL,
    topsoil_reuse REAL,
    source_note TEXT NOT NULL DEFAULT '',
    confirmed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS calculation_records (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    module TEXT NOT NULL,
    input_json TEXT NOT NULL,
    result_json TEXT NOT NULL,
    formula TEXT NOT NULL,
    formula_version TEXT NOT NULL,
    sources_json TEXT NOT NULL,
    status TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT '待人工确认',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS diagnoses (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS monitoring_records (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    monitored_at TEXT NOT NULL,
    location TEXT NOT NULL,
    longitude REAL,
    latitude REAL,
    personnel TEXT NOT NULL,
    photo_path TEXT NOT NULL DEFAULT '',
    condition_text TEXT NOT NULL,
    disturbed_area REAL,
    measures_text TEXT NOT NULL DEFAULT '',
    issues_text TEXT NOT NULL DEFAULT '',
    rectification_text TEXT NOT NULL DEFAULT '',
    source_note TEXT NOT NULL DEFAULT '',
    confirmed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS acceptance_records (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    measure_name TEXT NOT NULL,
    category TEXT NOT NULL,
    design_quantity REAL,
    actual_quantity REAL,
    unit TEXT NOT NULL,
    design_source TEXT NOT NULL DEFAULT '',
    actual_source TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT '待核查',
    issue TEXT NOT NULL DEFAULT '',
    rectification TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS review_findings (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    deliverable_type TEXT NOT NULL,
    expert TEXT NOT NULL,
    level TEXT NOT NULL,
    title TEXT NOT NULL,
    detail TEXT NOT NULL,
    recommendation TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT '待整改',
    resolution TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    resolved_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS knowledge_entries (
    id TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    number TEXT NOT NULL DEFAULT '',
    issuer TEXT NOT NULL DEFAULT '',
    publish_date TEXT NOT NULL DEFAULT '',
    effective_date TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT '有效',
    region TEXT NOT NULL DEFAULT '东营市',
    source_url TEXT NOT NULL DEFAULT '',
    verified_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS deliverables (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    path TEXT NOT NULL,
    version INTEGER NOT NULL,
    format TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT '工作稿',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS external_reviews (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    deliverable_id TEXT NOT NULL REFERENCES deliverables(id) ON DELETE CASCADE,
    document_id TEXT NOT NULL REFERENCES documents(id),
    reviewer_name TEXT NOT NULL,
    organization TEXT NOT NULL,
    professional_title TEXT NOT NULL,
    expertise TEXT NOT NULL,
    reviewed_at TEXT NOT NULL,
    review_scope TEXT NOT NULL,
    conclusion TEXT NOT NULL,
    opinion TEXT NOT NULL,
    responsibility_statement TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS quality_gates (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    deliverable_id TEXT NOT NULL REFERENCES deliverables(id) ON DELETE CASCADE,
    external_review_id TEXT REFERENCES external_reviews(id),
    status TEXT NOT NULL,
    checks_json TEXT NOT NULL,
    deliverable_sha256 TEXT NOT NULL DEFAULT '',
    source_fingerprint TEXT NOT NULL,
    project_version INTEGER NOT NULL,
    confirmed_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS versions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    snapshot_json TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT '待办',
    priority TEXT NOT NULL DEFAULT '普通',
    due_date TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    completed_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS model_configs (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    provider TEXT NOT NULL,
    base_url TEXT NOT NULL,
    model TEXT NOT NULL,
    api_key_encrypted TEXT NOT NULL DEFAULT '',
    task_type TEXT NOT NULL DEFAULT '项目诊断',
    timeout INTEGER NOT NULL DEFAULT 60,
    is_default INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_review_runs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    deliverable_type TEXT NOT NULL,
    requested_by TEXT NOT NULL,
    input_json TEXT NOT NULL,
    input_sha256 TEXT NOT NULL,
    assignments_json TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    completed_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS ai_review_opinions (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES ai_review_runs ON DELETE CASCADE,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    expert TEXT NOT NULL,
    task TEXT NOT NULL,
    config_id TEXT NOT NULL REFERENCES model_configs(id),
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    status TEXT NOT NULL,
    raw_opinion TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    disposition TEXT NOT NULL DEFAULT '待人工甄别',
    disposition_note TEXT NOT NULL DEFAULT '',
    disposition_by TEXT NOT NULL DEFAULT '',
    disposition_at TEXT NOT NULL DEFAULT '',
    finding_id TEXT REFERENCES review_findings(id),
    created_at TEXT NOT NULL,
    completed_at TEXT NOT NULL DEFAULT '',
    UNIQUE(run_id, expert)
);

CREATE TABLE IF NOT EXISTS ai_review_dispositions (
    id TEXT PRIMARY KEY,
    opinion_id TEXT NOT NULL REFERENCES ai_review_opinions(id) ON DELETE CASCADE,
    decision TEXT NOT NULL,
    note TEXT NOT NULL,
    operator TEXT NOT NULL,
    finding_id TEXT REFERENCES review_findings(id),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS activity_logs (
    id TEXT PRIMARY KEY,
    project_id TEXT,
    action TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_documents_project ON documents(project_id);
CREATE INDEX IF NOT EXISTS idx_units_project ON engineering_units(project_id);
CREATE INDEX IF NOT EXISTS idx_calculations_project ON calculation_records(project_id);
CREATE INDEX IF NOT EXISTS idx_findings_project ON review_findings(project_id);
CREATE INDEX IF NOT EXISTS idx_external_reviews_project ON external_reviews(project_id);
CREATE INDEX IF NOT EXISTS idx_external_reviews_deliverable ON external_reviews(deliverable_id);
CREATE INDEX IF NOT EXISTS idx_quality_gates_deliverable ON quality_gates(deliverable_id);
CREATE INDEX IF NOT EXISTS idx_ai_review_runs_project ON ai_review_runs(project_id);
CREATE INDEX IF NOT EXISTS idx_ai_review_opinions_project ON ai_review_opinions(project_id);
CREATE INDEX IF NOT EXISTS idx_ai_review_opinions_run ON ai_review_opinions(run_id);
"""


def utc_now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def new_id() -> str:
    return uuid.uuid4().hex


class Database:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.connection = sqlite3.connect(self.path, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.execute("PRAGMA journal_mode = WAL")
        self.connection.executescript(SCHEMA)
        self.connection.commit()

    def close(self) -> None:
        with self._lock:
            self.connection.close()

    @contextmanager
    def transaction(self):
        with self._lock:
            try:
                yield self.connection
                self.connection.commit()
            except Exception:
                self.connection.rollback()
                raise

    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self.transaction() as connection:
            return connection.execute(sql, tuple(params))

    def insert(self, table: str, data: dict[str, Any]) -> str:
        record = dict(data)
        primary_key = "project_id" if table == "businesses" else "id"
        if primary_key == "id":
            record.setdefault("id", new_id())
        columns = ", ".join(record)
        placeholders = ", ".join("?" for _ in record)
        self.execute(
            f"INSERT INTO {table} ({columns}) VALUES ({placeholders})",
            list(record.values()),
        )
        return str(record[primary_key])

    def update(self, table: str, record_id: str, data: dict[str, Any], id_column: str = "id") -> None:
        if not data:
            return
        assignments = ", ".join(f"{column} = ?" for column in data)
        self.execute(
            f"UPDATE {table} SET {assignments} WHERE {id_column} = ?",
            [*data.values(), record_id],
        )

    def get(self, table: str, record_id: str, id_column: str = "id") -> dict[str, Any] | None:
        row = self.connection.execute(
            f"SELECT * FROM {table} WHERE {id_column} = ?", (record_id,)
        ).fetchone()
        return dict(row) if row else None

    def one(self, sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
        row = self.connection.execute(sql, tuple(params)).fetchone()
        return dict(row) if row else None

    def all(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        rows = self.connection.execute(sql, tuple(params)).fetchall()
        return [dict(row) for row in rows]

    def setting(self, key: str, default: str = "") -> str:
        row = self.one("SELECT value FROM settings WHERE key = ?", (key,))
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        self.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    def log(self, action: str, detail: str = "", project_id: str | None = None) -> None:
        self.insert(
            "activity_logs",
            {
                "project_id": project_id,
                "action": action,
                "detail": detail,
                "created_at": utc_now(),
            },
        )

    def snapshot(self, project_id: str, entity_type: str, entity_id: str, snapshot: dict[str, Any], reason: str) -> None:
        self.insert(
            "versions",
            {
                "project_id": project_id,
                "entity_type": entity_type,
                "entity_id": entity_id,
                "snapshot_json": json.dumps(snapshot, ensure_ascii=False, default=str),
                "reason": reason,
                "created_at": utc_now(),
            },
        )

    def integrity_check(self) -> str:
        row = self.connection.execute("PRAGMA integrity_check").fetchone()
        return str(row[0])
