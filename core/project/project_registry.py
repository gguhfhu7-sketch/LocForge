"""ProjectRegistry — the structured, persistent index of all LocForge projects.

A single JSON file (``<data>/projects_registry.json``) keeps one entry per
project so the start page can list recent work even after the app restarts:

    {
      "id": "a1b2c3d4",
      "name": "My Game PT-BR",
      "path": "C:/.../My Game PT-BR.locforge.json",
      "description": "...",
      "source_lang": "English",
      "target_lang": "فارسی",
      "source_file": "C:/.../dialogues.txt",
      "created_at": "2026-01-01T10:00:00",
      "updated_at": "2026-01-02T22:10:00",
      "last_opened": "2026-01-03T08:00:00",
      "statistics": {"total": 120, "translated": 40, "failed": 0, "percent": 33.3}
    }

The registry never duplicates project content — the project document itself
(``.locforge.json``) stays the single source of truth. If a registry entry
points to a missing file, it is reported as ``missing`` so the UI can show a
clear status instead of failing.

All methods are safe to call from any thread; writes are lock-protected and
corrupt registry files are recovered to an empty list instead of crashing.
"""

import json
import threading
import uuid
from datetime import datetime
from pathlib import Path

from core.utils.exceptions import ProjectError
from core.utils.logger import get_logger
from core.utils.paths import projects_registry_path

logger = get_logger("locforge.registry")

FILE_LOCK = threading.Lock()


class ProjectRegistry:

    KEY = "projects"

    def __init__(self):
        self._entries = []
        self.load()

    # ------------------------------------------------------------ io
    def load(self):
        path = projects_registry_path()
        entries = []
        if path.exists():
            try:
                document = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(document, dict):
                    entries = document.get(self.KEY, [])
                elif isinstance(document, list):  # very old layout
                    entries = document
            except (json.JSONDecodeError, OSError) as error:
                logger.warning(f"Registry unreadable, starting fresh: {error}")
                entries = []
        self._entries = [e for e in entries if isinstance(e, dict) and e.get("path")]
        return self._entries

    def save(self):
        path = projects_registry_path()
        try:
            with FILE_LOCK:
                path.parent.mkdir(parents=True, exist_ok=True)
                document = {
                    "format": "locforge-registry",
                    "version": 1,
                    "updated_at": datetime.now().isoformat(timespec="seconds"),
                    self.KEY: self._entries,
                }
                # Atomic write (audit §7.3): a crash mid-save must never
                # corrupt the registry and lose the whole project list.
                tmp = path.with_suffix(".json.tmp")
                tmp.write_text(
                    json.dumps(document, ensure_ascii=False, indent=1),
                    encoding="utf-8",
                )
                tmp.replace(path)
        except OSError as error:
            raise ProjectError(
                f"ذخیره فهرست پروژه‌ها ناموفق بود: {error}",
                f"Failed to save project registry: {error}",
            ) from error
        return path

    # ------------------------------------------------------- entries
    @staticmethod
    def _now():
        return datetime.now().isoformat(timespec="seconds")

    def add_or_update(
        self,
        path,
        name=None,
        description=None,
        source_lang=None,
        target_lang=None,
        source_file=None,
        statistics=None,
        opened=False,
    ):
        """Insert or refresh one project entry; returns the stored entry."""
        path = str(Path(path).resolve())
        existing = self.get(path)
        now = self._now()

        if existing is None:
            entry = {
                "id": uuid.uuid4().hex[:8],
                "path": path,
                "name": name or Path(path).stem,
                "description": description or "",
                "source_lang": source_lang or "",
                "target_lang": target_lang or "",
                "source_file": source_file or "",
                "created_at": now,
                "updated_at": now,
                "last_opened": now if opened else "",
                "statistics": statistics or {},
            }
            self._entries.insert(0, entry)
        else:
            entry = existing
            if name:
                entry["name"] = name
            if description is not None:
                entry["description"] = description
            if source_lang:
                entry["source_lang"] = source_lang
            if target_lang:
                entry["target_lang"] = target_lang
            if source_file:
                entry["source_file"] = source_file
            if statistics is not None:
                entry["statistics"] = statistics
            entry["updated_at"] = now
            if opened:
                entry["last_opened"] = now
            # move to front (most recently touched first)
            self._entries.remove(entry)
            self._entries.insert(0, entry)

        self.save()
        return entry

    def remove(self, path, delete_file=False):
        """Remove an entry; optionally delete the project file itself."""
        path = str(Path(path).resolve())
        entry = self.get(path)
        self._entries = [e for e in self._entries if str(e.get("path")) != path]
        self.save()

        if delete_file and entry:
            file_path = Path(entry["path"])
            try:
                if file_path.exists():
                    file_path.unlink()
                    logger.info(f"Project file deleted: {file_path}")
            except OSError as error:
                raise ProjectError(
                    f"حذف فایل پروژه ناموفق بود: {error}",
                    f"Failed to delete project file: {error}",
                ) from error

    def rename_path(self, old_path, new_path, new_name=None):
        """Update entries after the underlying project file was renamed."""
        old_path = str(Path(old_path).resolve())
        new_path = str(Path(new_path).resolve())
        for entry in self._entries:
            if str(entry.get("path")) == old_path:
                entry["path"] = new_path
                if new_name:
                    entry["name"] = new_name
                entry["updated_at"] = self._now()
        self.save()

    # -------------------------------------------------------- queries
    def get(self, path):
        path = str(Path(path).resolve())
        for entry in self._entries:
            if str(entry.get("path")) == path:
                return entry
        return None

    def entries(self, check_files=True):
        """Return all entries, newest first; flags missing project files."""
        result = []
        for entry in self._entries:
            data = dict(entry)
            if check_files:
                data["exists"] = Path(data["path"]).exists()
            else:
                data["exists"] = True
            result.append(data)
        return result

    def most_recent(self):
        """The last project the user worked on (last_opened, then updated)."""
        candidates = [e for e in self._entries if Path(e["path"]).exists()]
        if not candidates:
            return None

        def sort_key(entry):
            stamp = entry.get("last_opened") or entry.get("updated_at") or ""
            return stamp or ""

        candidates.sort(key=sort_key, reverse=True)
        return dict(candidates[0])

    def count(self):
        return len(self._entries)
