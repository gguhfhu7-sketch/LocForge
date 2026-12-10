"""Portable path management for LocForge.

The application must work from any directory (and inside a PyInstaller
bundle) without absolute paths. Resolution order for the writable data
directory:

1. ``<project root>/data`` (portable mode, preferred)
2. ``~/.locforge`` (fallback when the project directory is read-only,
   e.g. ``C:\\Program Files``)

``project_root()`` works both when running from source (LocForge folder
containing ``main.py``) and inside a PyInstaller bundle (``sys._MEIPASS``).
"""

import os
import sys
from pathlib import Path


def project_root() -> Path:
    """Return the directory that contains the application resources."""
    if getattr(sys, "frozen", False):
        # Running inside a PyInstaller bundle; resources live in _MEIPASS.
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[2]


def data_dir() -> Path:
    """Return a writable directory for settings/projects/logs."""
    override = os.environ.get("LOCFORGE_DATA_DIR")
    if override:
        path = Path(override)
        path.mkdir(parents=True, exist_ok=True)
        return path
    candidates = []
    if getattr(sys, "frozen", False):
        # Portable mode: keep data next to the EXE, not inside _MEIPASS.
        candidates.append(Path(sys.executable).parent / "data")
    candidates.append(project_root() / "data")
    candidates.append(Path.home() / ".locforge")
    for candidate in candidates:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / ".write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return candidate
        except OSError:
            continue
    # Last resort: current working directory.
    fallback = Path.cwd() / "data"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def config_dir() -> Path:
    """Directory with shipped default configuration files."""
    return project_root() / "config"


def logs_dir() -> Path:
    path = data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def projects_dir() -> Path:
    path = data_dir() / "projects"
    path.mkdir(parents=True, exist_ok=True)
    return path


def projects_registry_path() -> Path:
    return data_dir() / "projects_registry.json"


def session_state_path() -> Path:
    """Persistent pointer to the workspace the user was last working on."""
    return data_dir() / "session_state.json"


def default_settings_path() -> Path:
    return config_dir() / "default_settings.json"


def user_settings_path() -> Path:
    override = os.environ.get("LOCFORGE_SETTINGS")
    if override:
        return Path(override)
    return data_dir() / "settings.json"


def recent_projects_path() -> Path:
    return data_dir() / "recent_projects.json"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))
