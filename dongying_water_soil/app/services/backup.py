from __future__ import annotations

import hashlib
import json
import sqlite3
import tempfile
import zipfile
from pathlib import Path

from app.database import Database, utc_now
from app.paths import ensure_data_layout


class BackupService:
    def __init__(self, db: Database):
        self.db = db
        self.paths = ensure_data_layout()

    @staticmethod
    def _digest(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def create(self, destination: str | Path) -> Path:
        target = Path(destination)
        if target.suffix.lower() != ".zip":
            target = target.with_suffix(".zip")
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as temp_dir:
            snapshot = Path(temp_dir) / "water_soil.db"
            backup_connection = sqlite3.connect(snapshot)
            self.db.connection.backup(backup_connection)
            backup_connection.close()
            manifest = {
                "format": "DYSWC-BACKUP-1",
                "created_at": utc_now(),
                "database_sha256": self._digest(snapshot),
            }
            with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.write(snapshot, "water_soil.db")
                archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
                for folder_name in ("projects", "exports"):
                    folder = self.paths[folder_name]
                    for path in folder.rglob("*"):
                        if path.is_file():
                            archive.write(path, str(path.relative_to(self.paths["root"])))
        self.db.log("创建本地备份", target.name)
        return target

    def inspect(self, source: str | Path) -> dict:
        source = Path(source)
        with zipfile.ZipFile(source) as archive:
            if "manifest.json" not in archive.namelist() or "water_soil.db" not in archive.namelist():
                raise ValueError("不是有效的平台备份文件")
            manifest = json.loads(archive.read("manifest.json"))
            if manifest.get("format") != "DYSWC-BACKUP-1":
                raise ValueError("备份格式版本不受支持")
            if hashlib.sha256(archive.read("water_soil.db")).hexdigest() != manifest["database_sha256"]:
                raise ValueError("备份数据库校验失败，文件可能已损坏")
        return manifest

    def restore_and_close(self, source: str | Path) -> Path:
        source = Path(source)
        self.inspect(source)
        safety = self.paths["backups"] / f"恢复前自动备份_{utc_now().replace(':', '-')}.zip"
        self.create(safety)
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            with zipfile.ZipFile(source) as archive:
                for member in archive.namelist():
                    target = (temp / member).resolve()
                    if temp.resolve() not in target.parents and target != temp.resolve():
                        raise ValueError("备份包含不安全路径")
                archive.extractall(temp)
            restored_db = sqlite3.connect(temp / "water_soil.db")
            result = restored_db.execute("PRAGMA integrity_check").fetchone()[0]
            restored_db.close()
            if result != "ok":
                raise ValueError("备份数据库完整性检查失败")
            self.db.close()
            for folder_name in ("projects", "exports"):
                source_folder = temp / folder_name
                if source_folder.exists():
                    target_folder = self.paths[folder_name]
                    if target_folder.exists():
                        for path in target_folder.glob("*"):
                            if path.is_dir():
                                import shutil
                                shutil.rmtree(path)
                            else:
                                path.unlink()
                    import shutil
                    shutil.copytree(source_folder, target_folder, dirs_exist_ok=True)
            import shutil
            shutil.copy2(temp / "water_soil.db", self.paths["database"])
            for suffix in ("-wal", "-shm"):
                extra = Path(str(self.paths["database"]) + suffix)
                if extra.exists():
                    extra.unlink()
        return safety
