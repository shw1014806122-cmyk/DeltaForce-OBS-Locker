from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from app.database import Database, utc_now
from app.paths import ensure_data_layout


class BackupService:
    def __init__(self, db: Database):
        self.db = db
        self.paths = ensure_data_layout()

    @staticmethod
    def _digest(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        return digest.hexdigest()

    @staticmethod
    def _zip_digest(archive: zipfile.ZipFile, member: str) -> str:
        digest = hashlib.sha256()
        with archive.open(member) as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        return digest.hexdigest()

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
            files: dict[str, dict] = {}
            payload: list[tuple[Path, str]] = []
            for folder_name in ("projects", "exports"):
                folder = self.paths[folder_name]
                for path in folder.rglob("*"):
                    if path.is_file() and path.resolve() != target.resolve():
                        member = path.relative_to(self.paths["root"]).as_posix()
                        files[member] = {"sha256": self._digest(path), "size": path.stat().st_size}
                        payload.append((path, member))
            manifest = {
                "format": "DYSWC-BACKUP-2",
                "created_at": utc_now(),
                "database_sha256": self._digest(snapshot),
                "files": files,
                "model_key_included": False,
                "notice": "模型密钥及本机密钥文件不纳入备份；在其他设备恢复后须重新录入API密钥。",
            }
            with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.write(snapshot, "water_soil.db")
                for path, member in payload:
                    archive.write(path, member)
                archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        self.db.log("创建本地备份", target.name)
        return target

    def inspect(self, source: str | Path) -> dict:
        source = Path(source)
        with zipfile.ZipFile(source) as archive:
            names = archive.namelist()
            if "manifest.json" not in names or "water_soil.db" not in names:
                raise ValueError("不是有效的平台备份文件")
            if len(names) != len(set(names)):
                raise ValueError("备份包含重复文件路径，已拒绝恢复")
            manifest = json.loads(archive.read("manifest.json"))
            if manifest.get("format") != "DYSWC-BACKUP-2":
                raise ValueError("备份格式版本不受支持；旧格式请使用原版本核验后重新创建备份")
            files = manifest.get("files")
            if not isinstance(files, dict):
                raise ValueError("备份缺少项目档案校验清单")
            for name in names:
                member = PurePosixPath(name)
                if member.is_absolute() or ".." in member.parts or "\\" in name:
                    raise ValueError("备份包含不安全路径")
                if name not in {"manifest.json", "water_soil.db"} and not name.startswith(("projects/", "exports/")):
                    raise ValueError("备份包含允许范围之外的文件")
            expected = {"manifest.json", "water_soil.db", *files}
            if set(names) != expected:
                raise ValueError("备份文件清单与压缩包内容不一致")
            if self._zip_digest(archive, "water_soil.db") != manifest.get("database_sha256"):
                raise ValueError("备份数据库校验失败，文件可能已损坏")
            for name, record in files.items():
                if not isinstance(record, dict) or archive.getinfo(name).file_size != record.get("size"):
                    raise ValueError(f"备份文件大小校验失败：{name}")
                if self._zip_digest(archive, name) != record.get("sha256"):
                    raise ValueError(f"备份文件SHA-256校验失败：{name}")
        return manifest

    def restore_and_close(self, source: str | Path) -> Path:
        source = Path(source)
        self.inspect(source)
        safety = self.paths["backups"] / f"恢复前自动备份_{utc_now().replace(':', '-')}.zip"
        self.create(safety)
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            with zipfile.ZipFile(source) as archive:
                archive.extractall(temp)
            restored_db = sqlite3.connect(temp / "water_soil.db")
            result = restored_db.execute("PRAGMA integrity_check").fetchone()[0]
            restored_db.close()
            if result != "ok":
                raise ValueError("备份数据库完整性检查失败")
            self.db.close()
            for folder_name in ("projects", "exports"):
                source_folder = temp / folder_name
                target_folder = self.paths[folder_name]
                if target_folder.exists():
                    shutil.rmtree(target_folder)
                target_folder.mkdir(parents=True, exist_ok=True)
                if source_folder.exists():
                    shutil.copytree(source_folder, target_folder, dirs_exist_ok=True)
            shutil.copy2(temp / "water_soil.db", self.paths["database"])
            for suffix in ("-wal", "-shm"):
                extra = Path(str(self.paths["database"]) + suffix)
                if extra.exists():
                    extra.unlink()
        return safety
