from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from app.database import Database
from app.paths import ensure_data_layout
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


class AppContext(QObject):
    project_changed = Signal(str)
    data_changed = Signal()

    def __init__(self):
        super().__init__()
        self.paths = ensure_data_layout()
        self.db = Database(self.paths["database"])
        seed_public_data(self.db)
        self.projects = ProjectService(self.db)
        self.documents = DocumentService(self.db)
        self.diagnostics = DiagnosisService(self.db)
        self.calculations = CalculationService(self.db)
        self.reports = ReportService(self.db)
        self.review = ReviewService(self.db)
        self.models = ModelService(self.db)
        self.knowledge = KnowledgeService(self.db)
        self.backups = BackupService(self.db)
        self.archive = ArchiveService(self.db)
        self.gis = GISService()
        self.cad = CADService()
        self.current_project_id = ""
        saved = self.db.setting("current_project_id")
        projects = self.projects.list()
        if saved and self.db.get("projects", saved):
            self.current_project_id = saved
        elif projects:
            real = next((item for item in projects if not item["is_sample"]), projects[0])
            self.current_project_id = real["id"]

    def set_project(self, project_id: str) -> None:
        if not self.db.get("projects", project_id):
            return
        self.current_project_id = project_id
        self.db.set_setting("current_project_id", project_id)
        self.project_changed.emit(project_id)

    def current_project(self) -> dict | None:
        if not self.current_project_id:
            return None
        return self.db.get("projects", self.current_project_id)

    def require_project(self) -> dict:
        project = self.current_project()
        if not project:
            raise ValueError("请先在项目管理中创建或选择一个项目")
        return project

    def touch(self) -> None:
        self.data_changed.emit()
