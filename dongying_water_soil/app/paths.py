from __future__ import annotations

import os
import sys
from pathlib import Path

from app import APP_NAME


def get_app_data_dir() -> Path:
    override = os.environ.get("DYSWC_DATA_DIR")
    if override:
        path = Path(override).expanduser()
    elif sys.platform == "darwin":
        path = Path.home() / "Library" / "Application Support" / APP_NAME
    elif sys.platform == "win32":
        path = Path(os.environ.get("APPDATA", Path.home())) / APP_NAME
    else:
        path = Path.home() / ".dongying-water-soil"
    path.mkdir(parents=True, exist_ok=True)
    return path


def ensure_data_layout() -> dict[str, Path]:
    root = get_app_data_dir()
    paths = {
        "root": root,
        "database": root / "water_soil.db",
        "projects": root / "projects",
        "exports": root / "exports",
        "backups": root / "backups",
        "logs": root / "logs",
    }
    for key, path in paths.items():
        if key != "database":
            path.mkdir(parents=True, exist_ok=True)
    return paths
