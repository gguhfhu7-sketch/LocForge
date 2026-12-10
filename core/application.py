"""ApplicationController — the single coordinator between UI and core.

The bridge (Qt layer) only forwards calls here; every workflow is a plain
Python method so the whole application logic is testable without Qt:

- file lifecycle: select → confirm → analyze
- manual translation editing
- project save/load/new
- settings
- export preview/save
- provider configuration (keys, model, connection test)

AI translation itself runs through Translator inside a worker thread owned
by the bridge; this controller prepares and receives its data.
"""

import json
from pathlib import Path

from core.export.export_manager import ExportManager
from core.file_manager.file_manager import FileManager
from core.formats.encoding_detector import list_supported_encodings
from core.formats.file_metadata import FileMetadata
from core.formats.txt_parser import TXTParser
from core.project.project_manager import ProjectManager
from core.project.project_registry import ProjectRegistry
from core.project.workspace import WorkspaceStore
from core.providers.provider_config import ProviderConfig
from core.providers.provider_manager import ProviderManager
from core.settings.settings_manager import SettingsManager
from core.translation.text_analyzer import TextAnalyzer
from core.translation.translation_manager import TranslationManager
from core.translation.translator import Translator
from core.utils.exceptions import LocForgeError
from core.utils.logger import get_logger

logger = get_logger("locforge.app")


class ApplicationController:

    def __init__(self):
        self.settings = SettingsManager()
        self.file_manager = FileManager()
        self.analyzer = TextAnalyzer()
        self.translations = TranslationManager()
        self.export = ExportManager()
        self.project = ProjectManager(self.settings)
        self.registry = ProjectRegistry()
        self.workspace = WorkspaceStore(self.settings)
        self.project_meta = {}  # description, source_lang, target_lang, game file

        # --- multi-file workspace state ---
        self.ws_path = None       # folder of the open workspace project
        self.ws_doc = None        # project.json contents (cache)
        self._ws_dirty = False    # active file has unsaved translations
        # Write-through switch: the bridge turns this OFF while an AI run
        # streams results (per-segment disk writes would be wasteful) and
        # back ON afterwards. Manual edits always persist immediately.
        self._ws_write_through = True

        self.provider_manager = ProviderManager(self.settings.get_provider_config())
        self.translator = Translator(self.provider_manager, self.settings.get_provider_config())

        self._state_dirty = False
        logger.info("LocForge core initialized (data dir: %s)", Path(".").resolve().name)

    # ----------------------------------------------------------- files
    def select_file(self, path, encoding=None):
        """Load + parse a file. Returns a UI-friendly summary (no full text)."""
        parser = self.file_manager.parser
        result = parser.read_file(path, encoding=encoding)

        self.file_manager.current_file = result
        self.file_manager.confirmed = False
        self.translations.reset()
        self._state_dirty = False

        metadata = result["metadata"]
        preview_limit = int(self.settings.get("preview_line_limit", 100))
        preview = "".join(result["lines"][:preview_limit])

        return {
            "path": result["path"],
            "content": result["content"],
            "preview": preview,
            "preview_truncated": metadata.line_count > preview_limit,
            "lines": result["lines"],
            "line_endings": result["line_endings"],
            "metadata": metadata.to_dict(),
            "supported_encodings": list_supported_encodings(),
        }

    def confirm_file(self):
        return self.file_manager.confirm_file()

    def cancel_file(self):
        self.file_manager.clear()
        self.translations.reset()
        self._state_dirty = False

    def is_file_confirmed(self):
        return self.file_manager.is_confirmed()

    # -------------------------------------------------------- analysis
    def analyze_file(self):
        """Analyze the confirmed file and load entries into the manager."""
        if not self.file_manager.is_confirmed():
            raise LocForgeError("ابتدا فایل را تأیید کن.", "Confirm the file first.")
        current = self.file_manager.get_current_file()
        if current is None:
            raise LocForgeError("فایلی بارگذاری نشده است.", "No file loaded.")

        analysis = self.analyzer.analyze(current["content"], current["line_endings"])
        metadata = current["metadata"]
        metadata.translatable_lines = analysis["translatable_count"]

        self.translations.load_entries(
            analysis["entries"],
            source_metadata={
                "path": current["path"],
                "encoding": metadata.encoding,
                "newline": metadata.newline,
                "has_final_newline": metadata.has_final_newline,
            },
        )
        self._state_dirty = True

        return {
            "total_lines": analysis["total_lines"],
            "empty_lines": analysis["empty_lines"],
            "translatable_count": analysis["translatable_count"],
            "duplicates": sum(1 for e in analysis["entries"] if e.is_duplicate),
            "with_placeholders": sum(1 for e in analysis["entries"] if e.placeholders),
            "segments": [e.to_dict() for e in analysis["entries"]],
        }

    # ----------------------------------------------------- translation
    def update_translation(self, segment_id, text, force=False):
        result = self.translations.update_translation(segment_id, text, force=force)
        self._state_dirty = True
        self._ws_dirty = True
        # Write-through (LF-BUG-028): a manual edit is durable immediately,
        # so a crash can lose at most the very last keystroke — exactly what
        # the workspace module docstring promises. Skipped while an AI run
        # streams thousands of results (the bridge persists at batch
        # boundaries and at the end of the run instead).
        if self._ws_write_through:
            self._ws_persist_active_file()
        return result

    def apply_ai_result(self, segment_id, translated, error=None):
        result = self.translations.apply_ai_result(segment_id, translated, error)
        self._ws_dirty = True
        return result

    def reset_translation(self, segment_id):
        result = self.translations.reset_translation(segment_id)
        self._ws_dirty = True
        if self._ws_write_through:
            self._ws_persist_active_file()
        return result

    def apply_duplicate(self, segment_id):
        result = self.translations.apply_duplicate_source(segment_id)
        if result:
            self._ws_dirty = True
            if self._ws_write_through:
                self._ws_persist_active_file()
        return result

    def get_statistics(self):
        return self.translations.get_statistics()

    def get_segments(self):
        return self.translations.segments

    def search(self, query, scope="both", case_sensitive=False):
        return [dict(e) for e in self.translations.search(query, scope, case_sensitive)]

    def filter_entries(self, status=None, query=None):
        return [
            dict(e) for e in self.translations.filter_entries(status, query)
        ]

    # ---------------------------------------------------------- export
    def export_preview(self):
        current = self.file_manager.get_current_file()
        if current is None:
            raise LocForgeError("فایلی بارگذاری نشده است.", "No file loaded.")
        entries = self.translations.entries
        if not entries:
            raise LocForgeError(
                "ابتدا فایل را تحلیل کن تا خطوط قابل ترجمه شناسایی شوند.",
                "Analyze the file first.",
            )
        preview = self.export.build_preview(
            current["content"], entries, current["metadata"].encoding
        )
        preview["suggested_name"] = self.export.suggested_output_name(
            current["metadata"].name
        )
        return preview

    def save_output(self, output_path):
        current = self.file_manager.get_current_file()
        if current is None:
            raise LocForgeError("فایلی بارگذاری نشده است.", "No file loaded.")
        entries = self.translations.entries
        translated_count = sum(1 for e in entries if e["status"] == "translated")
        if translated_count == 0:
            raise LocForgeError(
                "هیچ خطی ترجمه نشده است؛ خروجی با صفر ترجمه بی‌معناست.",
                "Nothing has been translated yet.",
            )
        return self.export.export_file(
            output_path,
            current["content"],
            entries,
            current["metadata"].encoding,
            source_path=current["path"],
        )

    # --------------------------------------------------------- project
    def save_project(self, path=None):
        """Save the current workspace into a LocForge project document.

        With ``path=None`` the currently open project file is updated
        in place (quick save). Raises when no file has been loaded.
        """
        current = self.file_manager.get_current_file()
        if current is None:
            raise LocForgeError(
                "برای ذخیره پروژه ابتدا یک فایل انتخاب کن.",
                "Load a file first.",
            )
        if path is None:
            if not self.project.project_path:
                raise LocForgeError(
                    "هنوز مسیری برای پروژه مشخص نشده است.",
                    "No project path set.",
                )
            path = self.project.project_path

        provider_config = self.settings.get_provider_config()
        snapshot = {
            "provider": provider_config.provider,
            "model": provider_config.model,
            "batch_size": provider_config.batch_size,
            "system_prompt": self.translator.get_system_prompt(),
        }
        saved_path = self.project.save_project(
            path,
            current["path"],
            current["metadata"],
            current["content"],
            self.translations.entries,
            snapshot,
            meta=self._current_meta(current),
        )
        statistics = self.translations.get_statistics()
        if self.settings.get("auto_save_project", True):
            self.settings.add_recent_project(
                saved_path, self.project.project_name, f"{statistics['percent']}%"
            )
        self.registry.add_or_update(
            saved_path,
            name=self.project.project_name,
            source_file=current["path"],
            statistics=dict(statistics),
        )
        return {
            "path": saved_path,
            "name": self.project.project_name,
            "statistics": statistics,
        }

    def _current_meta(self, current):
        """Meta block saved inside the project document."""
        meta = dict(self.project_meta)
        meta.setdefault("name", self.project.project_name)
        meta["source_file"] = current["path"] or meta.get("source_file", "")
        return meta

    def load_project(self, path):
        data = self.project.load_project(path)

        # Rebuild the file manager state from the project document.
        metadata = data["metadata"]
        content = data["content"]
        lines = content.splitlines(keepends=True)

        from core.formats.encoding_detector import decode_bytes

        parser = TXTParser()
        fake_result = {
            "content": content,
            "lines": lines,
            "line_endings": self._line_endings(lines),
            "metadata": metadata,
            "original_bytes": None,
            "path": metadata.path or "",
        }
        self.file_manager.current_file = fake_result
        self.file_manager.confirmed = True
        self.translations.reset()
        self.translations.load_entries(data["entries"], source_metadata={"from_project": True})
        self._state_dirty = True

        # Restore translation settings saved with the project.
        settings_snapshot = data.get("settings", {})
        if settings_snapshot:
            for key in ("provider", "model", "batch_size", "system_prompt"):
                if settings_snapshot.get(key):
                    self.settings.set(key, settings_snapshot[key])
            self.settings.save()
            self.provider_manager.update_config(self.settings.get_provider_config())
            self.translator.update_config(self.settings.get_provider_config())

        preview_limit = int(self.settings.get("preview_line_limit", 100))
        self.project_meta = dict(data.get("meta", {}))
        self.registry.add_or_update(
            data["project_path"],
            name=data["project_name"],
            description=self.project_meta.get("description"),
            source_lang=self.project_meta.get("source_lang"),
            target_lang=self.project_meta.get("target_lang"),
            source_file=metadata.path or self.project_meta.get("source_file"),
            opened=True,
        )
        return {
            "path": metadata.path or "",
            "content": content,
            "preview": "".join(lines[:preview_limit]),
            "preview_truncated": metadata.line_count > preview_limit,
            "line_endings": fake_result["line_endings"],
            "metadata": metadata.to_dict(),
            "project_path": data["project_path"],
            "project_name": data["project_name"],
            "meta": data.get("meta", {}),
            "created_at": data.get("created_at", ""),
            "updated_at": data.get("updated_at", ""),
            "statistics": self.translations.get_statistics(),
            "segments": self.translations.segments,
        }

    @staticmethod
    def _line_endings(lines):
        endings = []
        for line in lines:
            if line.endswith("\r\n"):
                endings.append("CRLF")
            elif line.endswith("\n"):
                endings.append("LF")
            elif line.endswith("\r"):
                endings.append("CR")
            else:
                endings.append("NONE")
        return endings

    def project_state(self):
        info = self.project.project_info()
        meta = dict(self.project_meta)
        if info.get("path"):
            entry = self.registry.get(info["path"])
            if entry:
                meta.setdefault("updated_at", entry.get("updated_at", ""))
                meta.setdefault("name", entry.get("name", ""))
        return {
            **info,
            "has_project": bool(info.get("path")),
            "meta": meta,
            "statistics": self.translations.get_statistics(),
            "file_loaded": self.file_manager.get_current_file() is not None,
        }

    # ------------------------------------------------ project lifecycle
    def create_project(self, name, save_path, source_file, source_lang="",
                       target_lang="", description="", encoding=None):
        """Full «new project» pipeline from the wizard:

        1. validate inputs  2. load + parse the game file
        3. confirm + analyze (extract translatable texts)
        4. save the project document at ``save_path``
        5. register the project so it appears on the start page

        Returns the same payload as :meth:`load_project` so the UI can
        switch into the workspace with real data in one step.
        """
        name = (name or "").strip()
        if not name:
            raise LocForgeError("نام پروژه الزامی است.", "Project name is required.")
        if not source_file or not Path(source_file).exists():
            raise LocForgeError(
                f"فایل انتخاب‌شده پیدا نشد: {source_file}",
                "Selected source file does not exist.",
            )

        # A fresh workspace for the new project (close any previous one).
        self.cancel_file()
        self.project.project_path = None
        self.project.project_name = ""
        self.project_meta = {
            "name": name,
            "description": (description or "").strip(),
            "source_lang": (source_lang or "").strip(),
            "target_lang": (target_lang or "").strip(),
            "source_file": str(source_file),
        }

        # 2 + 3: load, confirm and analyze exactly like the manual flow.
        self.select_file(str(source_file), encoding=encoding)
        self.confirm_file()
        self.analyze_file()

        # 4: decide where the project document lives.
        current = self.file_manager.get_current_file()
        if not save_path:
            from core.utils.paths import projects_dir

            save_path = projects_dir() / f"{name}.locforge.json"
        result = self.save_project(str(save_path))

        preview_limit = int(self.settings.get("preview_line_limit", 100))
        self.registry.add_or_update(
            result["path"],
            name=name,
            description=self.project_meta["description"],
            source_lang=self.project_meta["source_lang"],
            target_lang=self.project_meta["target_lang"],
            source_file=current["path"],
            statistics=dict(result["statistics"]),
            opened=True,
        )
        logger.info(f"Project created: {result['path']} ({result['statistics']['total']} segments)")

        return {
            "path": current["path"],
            "preview": "".join(current["lines"][:preview_limit]),
            "preview_truncated": current["metadata"].line_count > preview_limit,
            "line_endings": self._line_endings(current["lines"]),
            "metadata": current["metadata"].to_dict(),
            "project_path": result["path"],
            "project_name": name,
            "meta": dict(self.project_meta),
            "statistics": result["statistics"],
            "segments": self.translations.segments,
        }

    def save_project_as(self, path):
        """«Save as» — store the current workspace under a new file."""
        result = self.save_project(path)
        self.registry.add_or_update(
            result["path"],
            name=result["name"],
            description=self.project_meta.get("description"),
            source_lang=self.project_meta.get("source_lang"),
            target_lang=self.project_meta.get("target_lang"),
            statistics=dict(result["statistics"]),
        )
        return result

    def rename_project(self, new_name):
        """Rename the open project file on disk + registry + state."""
        if not self.project.project_path:
            raise LocForgeError(
                "پروژه‌ای برای تغییر نام باز نیست.", "No project is open.",
            )
        old_path = self.project.project_path
        new_path = self.project.rename_project_file(old_path, new_name)
        self.project_meta["name"] = new_name
        self.registry.rename_path(old_path, new_path, new_name=new_name)
        return {"path": new_path, "name": new_name}

    def delete_project(self, path, delete_file=True):
        """Delete a project (registry entry + optionally its file)."""
        path = str(Path(path).resolve())
        is_current = self.project.project_path == path
        self.registry.remove(path, delete_file=delete_file)
        self.settings.remove_recent_project(path)
        if is_current:
            self.close_project()
        logger.info(f"Project deleted: {path}")

    def close_project(self):
        """Reset the workspace and forget the current project binding."""
        self.cancel_file()
        self.project.project_path = None
        self.project.project_name = ""
        self.project_meta = {}

    def list_projects(self):
        """All known projects with existence flags (for management page)."""
        return self.registry.entries(check_files=True)

    def get_start_state(self):
        """What the start page needs to decide what to show."""
        last = self.registry.most_recent()
        resume = self.ws_resume_session()
        return {
            "has_projects": self.registry.count() > 0,
            "projects_count": self.registry.count(),
            "last_project": last,
            "has_open_workspace": bool(self.ws_path),
            "resume": resume,
        }

    def autosave_current_project(self):
        """Best-effort save of the open project (used on app close)."""
        # Workspace projects save themselves (line-level write-through keeps
        # everything on disk); still run one final pass for safety.
        if self.ws_path:
            if not self.settings.get("auto_save_project", True):
                return None
            try:
                return self.ws_save()
            except Exception as error:  # noqa: BLE001
                logger.error(f"Workspace autosave on exit FAILED: {error}")
                return None
        if not self.project.project_path:
            return None
        if not self.settings.get("auto_save_project", True):
            return None
        try:
            return self.save_project(self.project.project_path)
        except Exception as error:  # noqa: BLE001
            logger.warning(f"Autosave on exit failed: {error}")
            return None

    # ================================================ workspace (multi-file)
    def _ws_session_read(self) -> dict:
        from core.utils.paths import session_state_path

        path = session_state_path()
        if not path.exists():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}

    def _ws_session_write(self) -> None:
        from core.utils.paths import session_state_path

        path = session_state_path()
        try:
            path.write_text(
                json.dumps(
                    {
                        "active_project": self.ws_path,
                        "active_file_id": (self.ws_doc or {}).get("active_file_id"),
                    },
                    ensure_ascii=False,
                    indent=1,
                ),
                encoding="utf-8",
            )
        except OSError as error:
            logger.warning(f"Session state not saved: {error}")

    def _ws_register(self, opened=False) -> None:
        """Mirror the workspace project into the shared registry."""
        if not self.ws_doc:
            return
        stats = self.ws_statistics()
        self.registry.add_or_update(
            str(Path(self.ws_path).resolve() / "project.json"),
            name=self.ws_doc.get("name", ""),
            description=self.ws_doc.get("description", ""),
            statistics=dict(stats),
            opened=opened,
        )

    def ws_statistics(self) -> dict:
        """Aggregated project statistics across ALL files."""
        total = translated = failed = 0
        for entry in (self.ws_doc or {}).get("files", []):
            stats = entry.get("stats", {})
            total += stats.get("total", 0)
            translated += stats.get("translated", 0)
            failed += stats.get("failed", 0)
        percent = round(translated / total * 100, 1) if total else 0.0
        return {
            "total": total,
            "translated": translated,
            "failed": failed,
            "pending": total - translated - failed,
            "percent": percent,
            "files": len((self.ws_doc or {}).get("files", [])),
        }

    def ws_state(self) -> dict:
        """Full state snapshot for the UI (project + files + active file)."""
        doc = self.ws_doc or {}
        active_id = doc.get("active_file_id")
        state = {
            "has_project": bool(self.ws_path),
            "project": {
                "path": self.ws_path or "",
                "name": doc.get("name", ""),
                "description": doc.get("description", ""),
                "created_at": doc.get("created_at", ""),
                "updated_at": doc.get("updated_at", ""),
                "files": doc.get("files", []),
                "active_file_id": active_id,
                "statistics": self.ws_statistics(),
            },
            "active_file_loaded": self.translations.has_entries(),
            "statistics": self.translations.get_statistics(),
            "projects_root": str(self.workspace.projects_root()),
        }
        # وقتی فایلی در هسته باز است، همان payload ویرایشگر هم برود تا UI
        # بعد از باز کردن/ادامه پروژه بلافاصله آماده ویرایش باشد.
        if self.ws_path and active_id and self.translations.has_entries():
            file_entry = next(
                (f for f in doc.get("files", []) if f["id"] == active_id), None
            )
            current = self.file_manager.get_current_file()
            if file_entry and current:
                preview_limit = int(self.settings.get("preview_line_limit", 100))
                state["loaded_file"] = {
                    "file": file_entry,
                    "metadata": current["metadata"].to_dict(),
                    "statistics": self.translations.get_statistics(),
                    "segments": self.translations.segments,
                }
        return state

    def ws_create_project(self, name, description="") -> dict:
        """Create a project with ONLY a name and enter its workspace."""
        result = self.workspace.create_project(name, description)
        self._ws_attach(result["dir"], result["document"], opened=True)
        self._ws_session_write()
        self._ws_register(opened=True)
        logger.info(f"Workspace created: {result['dir']}")
        return self.ws_state()

    def _ws_attach(self, project_dir, document, opened=False, active_file_id=None) -> None:
        """Bind the controller to a workspace project.

        LF-BUG-027: the ACTIVE file's unsaved translations are persisted
        BEFORE anything is replaced. If that save fails (disk full, ...),
        the switch is ABORTED instead of silently discarding the user's
        work.
        """
        try:
            self._ws_persist_active_file()
        except Exception as error:  # noqa: BLE001
            raise LocForgeError(
                f"ذخیره ترجمه‌های فایل فعال قبل از تعویض پروژه ناموفق بود: {error} — پروژه قبلی دست‌نخورده ماند.",
                "Saving the active file before switching projects failed; previous project is untouched.",
            ) from error
        self.ws_path = str(Path(project_dir).resolve())
        self.ws_doc = document
        # Leave any legacy/standalone file state behind — the workspace is
        # now the single source of truth for the UI.
        self.cancel_file()
        self.project.project_path = None
        self.project.project_name = ""
        target = active_file_id or document.get("active_file_id")
        if target:
            try:
                self._ws_load_file(target)
            except LocForgeError as error:
                logger.warning(f"Active file could not be restored: {error.message_fa}")
                self.ws_doc["active_file_id"] = None
                self.workspace.write_document(self.ws_path, self.ws_doc)
        self._ws_session_write()
        self._ws_register(opened=opened)

    def ws_open_project(self, path) -> dict:
        """Open a workspace project (folder or project.json).

        Legacy single-file ``.locforge.json`` projects are imported into a
        new workspace project so nothing the user already translated is
        lost.
        """
        path = Path(path)
        if path.suffix.lower() == ".json" and "locforge" in path.name.lower():
            return self.ws_import_legacy(path)
        if path.is_file() and path.name == "project.json":
            path = path.parent

        document = self.workspace.read_document(path)
        self._ws_attach(path, document, opened=True)
        logger.info(f"Workspace opened: {path}")
        return self.ws_state()

    def ws_import_legacy(self, path) -> dict:
        """Convert a v1/v2/v3 ``.locforge.json`` into a workspace project."""
        data = self.project.load_project(str(path))
        metadata = data["metadata"]
        name = (data.get("meta", {}) or {}).get("name") or data.get("project_name") \
            or metadata.name or "پروژه وارد‌شده"
        result = self.workspace.create_project(name, data.get("meta", {}).get("description", ""))
        self.workspace.import_content(
            result["dir"], metadata.name or "file.txt",
            data["content"], metadata, data["entries"],
        )
        # Re-read: import_content has appended the file to the document.
        document = self.workspace.read_document(result["dir"])
        self._ws_attach(result["dir"], document, opened=True)
        logger.info(f"Legacy project imported into workspace: {result['dir']}")
        state = self.ws_state()
        state["imported"] = True
        return state

    def _ws_load_file(self, file_id) -> dict:
        """Load one project file into the shared editor state."""
        data = self.workspace.read_file_data(self.ws_path, file_id)

        metadata = FileMetadata.from_dict(data["metadata"])
        content = data["content"]
        lines = content.splitlines(keepends=True)

        fake_result = {
            "content": content,
            "lines": lines,
            "line_endings": data["line_endings"],
            "metadata": metadata,
            "original_bytes": None,
            "path": data["file"].get("original_path", ""),
        }
        self.file_manager.current_file = fake_result
        self.file_manager.confirmed = True
        self.translations.reset()
        self.translations.load_entries(data["entries"], source_metadata={"from_workspace": True})
        self._state_dirty = True
        self._ws_dirty = False

        preview_limit = int(self.settings.get("preview_line_limit", 100))
        return {
            "file": data["file"],
            "content": content,
            "preview": "".join(lines[:preview_limit]),
            "preview_truncated": len(lines) > preview_limit,
            "line_endings": data["line_endings"],
            "metadata": metadata.to_dict(),
            "statistics": self.translations.get_statistics(),
            "segments": self.translations.segments,
        }

    def _ws_persist_active_file(self) -> None:
        """Write the in-memory translations of the active file to disk."""
        if not self.ws_path or not self.ws_doc or not self._ws_dirty:
            return
        active = (self.ws_doc or {}).get("active_file_id")
        if not active:
            return
        result = self.workspace.save_file_translations(
            self.ws_path, active, self.translations.entries
        )
        self._ws_refresh_doc_entry(result["file"])
        self._ws_dirty = False

    def _ws_refresh_doc_entry(self, file_entry: dict) -> None:
        """Sync a mutated file entry back into the cached document."""
        for index, entry in enumerate(self.ws_doc.get("files", [])):
            if entry["id"] == file_entry["id"]:
                self.ws_doc["files"][index] = file_entry
                break
        self.workspace.write_document(self.ws_path, self.ws_doc)

    def ws_save(self) -> dict:
        """Explicit save: persist translations + project.json + registry."""
        if not self.ws_path:
            raise LocForgeError(
                "پروژه‌ای برای ذخیره باز نیست.", "No workspace project is open."
            )
        self._ws_persist_active_file()
        self.workspace.write_document(self.ws_path, self.ws_doc)
        self._ws_register()
        stats = self.ws_statistics()
        logger.info(
            f"Workspace saved: {self.ws_doc.get('name')} — {stats['translated']}/{stats['total']} lines"
        )
        return {"name": self.ws_doc.get("name"), "statistics": stats}

    def ws_add_files(self, paths) -> dict:
        """Add one or more files to the open project (multi-select safe)."""
        if not self.ws_path:
            raise LocForgeError(
                "ابتدا یک پروژه باز کن.", "Open a project first."
            )
        # LF-BUG-023: auto-loading the first added file is for EMPTY
        # workspaces only — never steal the active file from the user when
        # the current active file simply has zero translatable entries.
        had_active = bool((self.ws_doc or {}).get("active_file_id"))
        added = []
        errors = []
        for path in paths:
            try:
                result = self.workspace.add_file(self.ws_path, str(path))
                added.append(result)
                self.ws_doc = self.workspace.read_document(self.ws_path)
            except LocForgeError as error:
                errors.append({"path": str(path), "error": error.message_fa})

        # The first file that lands in a workspace without any active file
        # becomes active automatically; its data is loaded so the user lands
        # in a ready editor. (workspace.add_file already persists
        # active_file_id.)
        loaded_file = None
        if added and not had_active and not self.translations.has_entries():
            first_id = added[0]["file"]["id"]
            self.ws_doc["active_file_id"] = first_id
            self.workspace.write_document(self.ws_path, self.ws_doc)
            loaded_file = self._ws_load_file(first_id)
            self._ws_session_write()

        self._ws_register()
        payload = self.ws_state()
        payload["added"] = [r["file"] for r in added]
        payload["errors"] = errors
        if loaded_file:
            loaded_file.pop("content", None)
            payload["loaded_file"] = loaded_file
        return payload

    def ws_open_file(self, file_id) -> dict:
        """Switch to another project file — the previous one is saved first."""
        if not self.ws_path:
            raise LocForgeError("ابتدا یک پروژه باز کن.", "Open a project first.")
        self._ws_persist_active_file()
        result = self._ws_load_file(file_id)
        self.workspace.set_active_file(self.ws_path, file_id)
        self.ws_doc = self.workspace.read_document(self.ws_path)
        self._ws_session_write()
        result.pop("content", None)
        return result

    def ws_remove_file(self, file_id) -> dict:
        """Remove a file AND its translations from the project."""
        if not self.ws_path:
            raise LocForgeError("ابتدا یک پروژه باز کن.", "Open a project first.")
        self._ws_persist_active_file()
        # LF-BUG-022: the decision below must be based on the DOCUMENT's
        # active_file_id, not on whether the in-memory editor happens to
        # hold entries — otherwise removing an active file with zero
        # translatable entries leaves file_manager.current_file pointing at
        # a deleted file.
        active_before = (self.ws_doc or {}).get("active_file_id")
        result = self.workspace.remove_file(self.ws_path, file_id)
        self.ws_doc = self.workspace.read_document(self.ws_path)

        if active_before == file_id:
            new_active = self.ws_doc.get("active_file_id")
            still_exists = new_active and any(
                f["id"] == new_active for f in self.ws_doc.get("files", [])
            )
            if still_exists:
                try:
                    self._ws_load_file(new_active)
                except LocForgeError as error:
                    logger.warning(f"Could not load next active file: {error.message_fa}")
                    self.cancel_file()
            else:
                self.cancel_file()
        self._ws_session_write()
        self._ws_register()
        state = self.ws_state()
        state["removed"] = result["removed"]
        return state

    def ws_reanalyze_file(self, file_id) -> dict:
        """Re-analyze a file; existing translations on identical lines stay."""
        if not self.ws_path:
            raise LocForgeError("ابتدا یک پروژه باز کن.", "Open a project first.")
        self._ws_persist_active_file()
        result = self.workspace.reanalyze_file(self.ws_path, file_id)
        self.ws_doc = self.workspace.read_document(self.ws_path)

        active = self.ws_doc.get("active_file_id")
        if active == file_id:
            load_result = self._ws_load_file(file_id)
        state = self.ws_state()
        state["file"] = result["file"]
        return state

    def ws_reload_file_encoding(self, encoding) -> dict:
        """Re-decode the ACTIVE file with a manual encoding (from the UI)."""
        if not self.ws_path:
            raise LocForgeError("ابتدا یک پروژه باز کن.", "Open a project first.")
        active = (self.ws_doc or {}).get("active_file_id")
        if not active:
            raise LocForgeError(
                "فایلی برای تغییر کدگذاری باز نیست.", "No active file."
            )
        result = self.workspace.reload_file_encoding(self.ws_path, active, encoding)
        self.ws_doc = self.workspace.read_document(self.ws_path)
        load_result = self._ws_load_file(active)
        load_result.pop("content", None)
        load_result["reencoded"] = result["file"].get("encoding")
        return load_result

    def ws_rename(self, new_name) -> dict:
        if not self.ws_path:
            raise LocForgeError(
                "پروژه‌ای برای تغییر نام باز نیست.", "No project is open."
            )
        document = self.workspace.rename_project(self.ws_path, new_name)
        self.ws_doc = document
        self._ws_register()
        return {"name": document["name"]}

    def ws_save_as(self, new_name) -> dict:
        """Duplicate the whole project folder under a new name."""
        if not self.ws_path:
            raise LocForgeError(
                "پروژه‌ای برای ذخیره باز نیست.", "No project is open."
            )
        self._ws_persist_active_file()
        result = self.workspace.duplicate_project(self.ws_path, new_name)
        self.registry.add_or_update(
            str(Path(result["dir"]) / "project.json"),
            name=result["document"]["name"],
            statistics=dict(self.ws_statistics()),
        )
        return {"path": result["dir"], "name": result["document"]["name"]}

    def ws_delete_project(self, path, delete_data=True) -> dict:
        """Delete a project from the registry and (optionally) disk.

        Handles BOTH kinds of registry entries (LF-BUG-031):
        - workspace projects: ``<folder>/project.json`` or a folder path;
        - legacy single-file projects: ``<name>.locforge.json`` — a FILE,
          which must be unlinked directly (rmtree on a file path silently
          does nothing and the registry entry survived).
        """
        path_str = str(Path(path).resolve())
        doc_path = Path(path_str)
        is_legacy = (
            doc_path.is_file()
            and doc_path.suffix.lower() == ".json"
            and "locforge" in doc_path.name.lower()
        )
        if doc_path.name == "project.json":
            folder = doc_path.parent
        elif is_legacy:
            folder = doc_path  # the file itself
        else:
            folder = doc_path

        ws_is_current = bool(
            self.ws_path and str(Path(self.ws_path).resolve()) == str(folder)
        )
        legacy_is_current = bool(
            self.project.project_path
            and str(Path(self.project.project_path).resolve()) == path_str
        )
        if ws_is_current:
            self.ws_close()
        if legacy_is_current:
            self.close_project()

        if is_legacy:
            self.registry.remove(path_str, delete_file=False)
            self.settings.remove_recent_project(path_str)
            if delete_data:
                try:
                    doc_path.unlink()
                except OSError as error:
                    raise LocForgeError(
                        f"حذف فایل پروژه قدیمی ناموفق بود: {error}",
                        f"Failed to delete legacy project file: {error}",
                    ) from error
        else:
            self.registry.remove(str(folder / "project.json"), delete_file=False)
            self.settings.remove_recent_project(str(folder / "project.json"))
            if delete_data:
                self.workspace.delete_project(folder)
        logger.info(f"Workspace project deleted: {folder}")
        return {"deleted": True, "path": str(folder)}

    def ws_close(self) -> dict:
        """Save + leave the workspace and return to the start screen state.

        LF-BUG-028: a failing save is NEVER swallowed — the caller (UI or
        slot) must see the error so the user can retry instead of losing
        the active file's work silently.
        """
        try:
            self._ws_persist_active_file()
        except Exception as error:  # noqa: BLE001
            logger.error(f"Save before close FAILED: {error}")
            raise LocForgeError(
                f"ذخیره قبل از بستن پروژه ناموفق بود: {error} — پروژه بسته نشد؛ دوباره تلاش کن.",
                "Saving before closing failed; the project stays open.",
            ) from error
        self.ws_path = None
        self.ws_doc = None
        self._ws_dirty = False
        self.cancel_file()
        self.project.project_path = None
        self.project.project_name = ""
        self._ws_session_write()
        logger.info("Workspace closed.")
        return {"closed": True}

    def ws_export_into_project(self, file_id=None) -> dict:
        """Export the given (or active) file into <project>/exports/.

        LF-BUG-001: exporting a NON-active file swaps the controller onto
        the target file. That swap happens inside ``try/finally`` so even
        when the export fails (bad encoding, disk error, ...) the previous
        active file is restored and the controller invariant
        ``current_file ↔ ws_doc.active_file_id`` is never broken.
        """
        if not self.ws_path:
            raise LocForgeError("ابتدا یک پروژه باز کن.", "Open a project first.")
        self._ws_persist_active_file()
        target_id = file_id or (self.ws_doc or {}).get("active_file_id")
        entry = next(
            (f for f in self.ws_doc.get("files", []) if f["id"] == target_id), None
        )
        if entry is None:
            raise LocForgeError("فایل موردنظر پیدا نشد.", "File not found.")
        if not entry.get("stats", {}).get("translated", 0):
            raise LocForgeError(
                f"هیچ خطی از «{entry['name']}» ترجمه نشده است؛ ابتدا ترجمه کن.",
                "Nothing has been translated in this file yet.",
            )

        was_active = (self.ws_doc.get("active_file_id") == target_id)
        swapped = False
        try:
            if not was_active:
                self._ws_load_file(target_id)
                swapped = True

            suggested = self.export.suggested_output_name(entry["name"])
            out_dir = self.workspace.exports_dir(self.ws_path)
            output_path = out_dir / suggested
            summary = self.export.export_file(
                output_path,
                self.file_manager.get_current_file()["content"],
                self.translations.entries,
                self.file_manager.get_current_file()["metadata"].encoding,
                source_path=entry.get("original_path") or None,
            )
            self.workspace.record_export(self.ws_path, target_id, summary["path"])
            return {"summary": summary}
        finally:
            if swapped:
                # The target file's in-memory entries came from disk and the
                # export never mutates them — nothing to persist here. Just
                # restore the previous active file, success or failure.
                self._ws_dirty = False
                active = self.ws_doc.get("active_file_id")
                if active and active != target_id:
                    self._ws_load_file(active)
                else:
                    self.cancel_file()

    def ws_set_projects_root(self, path) -> dict:
        """Change the folder where NEW projects are stored."""
        target = Path(path).expanduser()
        target.mkdir(parents=True, exist_ok=True)
        self.settings.set("projects_root", str(target))
        self.settings.save()
        return {"projects_root": str(target)}

    def ws_browse_add_files(self):
        """Native multi-file picker. Returns a list of chosen paths."""
        from PySide6.QtWidgets import QFileDialog

        paths, _ = QFileDialog.getOpenFileNames(
            None,
            "انتخاب فایل‌های متنی بازی (چندتایی)",
            "",
            "Text Files (*.txt);;All Files (*)",
        )
        return list(paths)

    def ws_recent_projects(self) -> list:
        """Registry entries enriched with live workspace info for the UI."""
        entries = self.registry.entries(check_files=True)
        enriched = []
        for entry in entries:
            data = dict(entry)
            doc_path = Path(entry["path"])
            is_workspace = doc_path.name == "project.json"
            data["kind"] = "workspace" if is_workspace else "legacy"
            files_count = None
            if is_workspace and doc_path.exists():
                try:
                    document = json.loads(doc_path.read_text(encoding="utf-8"))
                    files_count = len(document.get("files", []))
                    data["files_count"] = files_count
                    data["active_file_id"] = document.get("active_file_id")
                except (json.JSONDecodeError, OSError):
                    pass
            enriched.append(data)
        return enriched

    def ws_resume_session(self):
        """The project (if any) the user was last working on.

        Honours the «ادامه از آخرین وضعیت» setting (LF-BUG-012): when the
        user turns it off, no resume suggestion is produced at all.
        """
        if self.settings.get("continue_last_project", True) is False:
            return None
        session = self._ws_session_read()
        path = session.get("active_project")
        if not path or not Path(path).exists():
            return None
        try:
            document = self.workspace.read_document(path)
        except LocForgeError:
            return None
        return {
            "path": path,
            "name": document.get("name", ""),
            "active_file_id": session.get("active_file_id")
            or document.get("active_file_id"),
            "files_count": len(document.get("files", [])),
            "statistics": self._ws_document_stats(document),
        }

    @staticmethod
    def _ws_document_stats(document) -> dict:
        total = translated = failed = 0
        for entry in document.get("files", []):
            stats = entry.get("stats", {})
            total += stats.get("total", 0)
            translated += stats.get("translated", 0)
            failed += stats.get("failed", 0)
        percent = round(translated / total * 100, 1) if total else 0.0
        return {"total": total, "translated": translated, "failed": failed,
                "percent": percent, "files": len(document.get("files", []))}

    # ------------------------------------------------------- providers
    def provider_status(self):
        return {
            "providers": self.provider_manager.supported_providers(),
            "keyring_available": self.provider_manager.keyring_available,
            "has_key": {
                p["name"]: self.provider_manager.has_api_key(p["name"])
                for p in self.provider_manager.supported_providers()
            },
            "key_preview": {
                p["name"]: self.provider_manager.api_key_preview(p["name"])
                for p in self.provider_manager.supported_providers()
            },
            "current": {
                "provider": self.settings.get("provider"),
                "model": self.settings.get("model"),
                "base_url": self.settings.get("base_url"),
                "batch_size": self.settings.get("batch_size"),
                "max_retries": self.settings.get("max_retries"),
                "temperature": self.settings.get("temperature"),
                "timeout": self.settings.get("timeout"),
                "system_prompt": self.translator.get_system_prompt(),
            },
        }

    def save_api_key(self, provider, key):
        return self.provider_manager.set_api_key(provider, key)

    def delete_api_key(self, provider):
        return self.provider_manager.delete_api_key(provider)

    def update_ai_settings(self, data: dict):
        """Persist provider/model/prompt/batch settings and rebuild clients."""
        allowed = {
            "provider", "model", "base_url", "temperature", "timeout",
            "max_retries", "batch_size", "system_prompt",
        }
        for key, value in data.items():
            if key in allowed:
                self.settings.set(key, value)
        self.settings.save()
        config = self.settings.get_provider_config()
        self.provider_manager.update_config(config)
        self.translator.update_config(config)
        return {"ok": True, "message": "تنظیمات هوش مصنوعی ذخیره شد."}

    def test_ai_connection(self):
        return self.translator.test_connection()

    def list_ai_models(self):
        return self.translator.list_models()
