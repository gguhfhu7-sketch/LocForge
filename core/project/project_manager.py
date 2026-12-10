"""Project save/load — a LocForge project is one self-contained JSON file.

A project embeds everything needed to resume work even if the original
game file has moved:

- source file metadata + full original content (zlib+base64 compressed)
- every analyzed entry with its translation, status, error, placeholders
- translation settings (provider, model, batch size, system prompt)
- statistics snapshot
- project meta (name, description, source/target languages, game file)

The original file is therefore NEVER modified by LocForge and projects are
portable between machines. Version 3 adds the ``meta`` block; version 2
files (without meta) still load transparently.
"""

import base64
import json
import zlib
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from core.formats.file_metadata import FileMetadata
from core.formats.text_entry import TextEntry
from core.utils.exceptions import ProjectError
from core.utils.logger import get_logger

logger = get_logger("locforge.project")

PROJECT_FORMAT = "locforge-project"
PROJECT_VERSION = 3
PROJECT_SUFFIX = ".locforge.json"
# Embed the original content only below this raw size; above it, store the
# path and require the file to exist when reopening.
MAX_EMBED_BYTES = 64 * 1024 * 1024


class ProjectManager:

    def __init__(self, settings_manager=None):
        self.settings = settings_manager
        self.project_path = None
        self.project_name = ""

    # ------------------------------------------------------------ save
    def save_project(self, path, source_path, metadata, content, entries, settings_snapshot, meta=None):
        """Write the project document.

        ``meta`` carries the wizard information (description, languages,
        game file). When updating an existing document the original
        ``created_at`` is preserved.
        """
        path = Path(path)
        if not str(path).lower().endswith(PROJECT_SUFFIX):
            path = path.with_suffix(PROJECT_SUFFIX)

        # Preserve the original creation date when overwriting a project.
        previous_created = None
        previous_meta = {}
        if path.exists():
            try:
                old = json.loads(path.read_text(encoding="utf-8"))
                previous_created = old.get("created_at")
                previous_meta = old.get("meta", {})
            except (json.JSONDecodeError, OSError):
                pass

        merged_meta = dict(previous_meta)
        merged_meta.update(meta or {})

        stat_size = 0
        try:
            stat_size = Path(source_path).stat().st_size
        except OSError:
            pass

        embed = stat_size <= MAX_EMBED_BYTES
        document = {
            "format": PROJECT_FORMAT,
            "version": PROJECT_VERSION,
            "created_at": previous_created or datetime.now().isoformat(timespec="seconds"),
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "project_name": path.name[: -len(PROJECT_SUFFIX)] if str(path).lower().endswith(PROJECT_SUFFIX) else path.stem,
            "meta": merged_meta,
            "source": {
                "path": str(source_path or ""),
                "embedded": embed,
                "content_b64": None,
                "metadata": metadata.to_dict() if isinstance(metadata, FileMetadata) else dict(metadata or {}),
            },
            "settings": settings_snapshot,
            "statistics": self._statistics(entries),
            "entries": [self._entry_to_json(e) for e in entries],
        }

        if embed and content is not None:
            document["source"]["content_b64"] = base64.b64encode(
                zlib.compress(content.encode("utf-8"), 6)
            ).decode("ascii")

        try:
            # The wizard may point to a folder that does not exist yet
            # (e.g. "C:/Games/Translations/") — create it on demand.
            path.parent.mkdir(parents=True, exist_ok=True)
            # Atomic write (audit §7.3): crash-safe like the workspace store.
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(document, ensure_ascii=False, indent=1), encoding="utf-8"
            )
            tmp.replace(path)
        except OSError as error:
            raise ProjectError(
                f"ذخیره پروژه ناموفق بود: {error}", f"Failed to save project: {error}"
            ) from error

        self.project_path = str(path.resolve())
        self.project_name = document.get("project_name") or (
            path.name[: -len(PROJECT_SUFFIX)]
            if str(path).lower().endswith(PROJECT_SUFFIX)
            else path.stem
        )
        logger.info(f"Project saved: {self.project_path}")
        return self.project_path

    def _entry_to_json(self, entry):
        if isinstance(entry, dict):
            data = dict(entry)
        else:
            data = asdict(entry)
        # drop derived/verbose keys not needed to resume
        data.pop("protected_text", None)
        return data

    @staticmethod
    def _statistics(entries):
        total = len(entries)
        translated = 0
        failed = 0
        for entry in entries:
            status = entry.get("status") if isinstance(entry, dict) else entry.status
            if status == "translated":
                translated += 1
            elif status == "failed":
                failed += 1
        percent = round(translated / total * 100, 1) if total else 0.0
        return {"total": total, "translated": translated, "failed": failed, "percent": percent}

    # ------------------------------------------------------------ load
    def load_project(self, path):
        path = Path(path)
        if not path.exists():
            raise ProjectError("فایل پروژه وجود ندارد.", "Project file does not exist.")

        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as error:
            raise ProjectError(
                f"فایل پروژه قابل خواندن نیست: {error}", f"Cannot read project file: {error}"
            ) from error

        if document.get("format") != PROJECT_FORMAT:
            raise ProjectError(
                "این فایل یک پروژه LocForge نیست.", "Not a LocForge project file."
            )

        source = document.get("source", {})
        metadata = FileMetadata.from_dict(source.get("metadata", {}))
        entries = [TextEntry.from_dict(e) for e in document.get("entries", [])]
        settings_snapshot = document.get("settings", {})
        meta = dict(document.get("meta", {}))

        content = None
        if source.get("content_b64"):
            try:
                content = zlib.decompress(
                    base64.b64decode(source["content_b64"])
                ).decode("utf-8")
            except (zlib.error, ValueError, UnicodeDecodeError) as error:
                raise ProjectError(
                    f"محتوای اصلی فایل داخل پروژه خراب است: {error}",
                    f"Embedded source content is corrupt: {error}",
                ) from error
        elif source.get("path"):
            source_path = Path(source["path"])
            if source_path.exists():
                # Re-read bytes; decode with stored metadata encoding.
                from core.formats.encoding_detector import decode_bytes

                try:
                    content, metadata.encoding = decode_bytes(
                        source_path.read_bytes(), metadata.encoding
                    )
                except ValueError as error:
                    raise ProjectError(str(error)) from error
            else:
                raise ProjectError(
                    "محتوای اصلی داخل پروژه ذخیره نشده و فایل اصلی پیدا نشد: "
                    + str(source_path),
                    "Source file missing and content not embedded.",
                )

        # Re-derive protected text (not serialized to keep files small).
        from core.translation.placeholder_protector import PlaceholderProtector

        protector = PlaceholderProtector()
        entry_dicts = []
        for entry in entries:
            data = entry.to_dict()
            if not data.get("protected_text"):
                protection = protector.protect(data["original"])
                data["protected_text"] = protection["protected_text"]
            entry_dicts.append(data)

        self.project_path = str(path.resolve())
        self.project_name = (
            path.name[: -len(PROJECT_SUFFIX)]
            if str(path).lower().endswith(PROJECT_SUFFIX)
            else path.stem
        )
        logger.info(f"Project loaded: {self.project_path} ({len(entry_dicts)} entries)")

        return {
            "content": content,
            "metadata": metadata,
            "entries": entry_dicts,
            "settings": settings_snapshot,
            "meta": meta,
            "project_path": self.project_path,
            "project_name": self.project_name,
            "updated_at": document.get("updated_at", ""),
            "created_at": document.get("created_at", ""),
        }

    def project_info(self):
        return {"path": self.project_path, "name": self.project_name}

    # --------------------------------------------------------- rename
    def rename_project_file(self, old_path, new_name):
        """Rename the project file (and its internal name) on disk.

        Returns the new absolute path. Raises ProjectError when the target
        name is invalid, the file is missing, or the target exists.
        """
        old_path = Path(old_path)
        new_name = (new_name or "").strip()
        if not new_name:
            raise ProjectError("نام جدید پروژه نمی‌تواند خالی باشد.", "New project name is empty.")
        invalid_chars = '<>:"/\\|?*'
        if any(ch in new_name for ch in invalid_chars):
            raise ProjectError(
                f"نام پروژه نمی‌تواند این کاراکترها را داشته باشد: {invalid_chars}",
                "Project name contains invalid characters.",
            )
        if not old_path.exists():
            raise ProjectError("فایل پروژه وجود ندارد؛ امکان تغییر نام نیست.", "Project file missing.")

        new_path = old_path.with_name(new_name + PROJECT_SUFFIX)
        if new_path.resolve() == old_path.resolve():
            self.project_name = new_name
            return str(old_path.resolve())
        if new_path.exists():
            raise ProjectError(
                f"پروژه‌ای با این نام از قبل وجود دارد: {new_path.name}",
                "A project with this name already exists.",
            )

        try:
            document = json.loads(old_path.read_text(encoding="utf-8"))
            document["project_name"] = new_name
            document["updated_at"] = datetime.now().isoformat(timespec="seconds")
            if isinstance(document.get("meta"), dict):
                document["meta"]["name"] = new_name
            # Atomic write (audit §7.3) before the old file is unlinked.
            tmp = new_path.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(document, ensure_ascii=False, indent=1), encoding="utf-8"
            )
            tmp.replace(new_path)
            old_path.unlink()
        except (OSError, json.JSONDecodeError) as error:
            raise ProjectError(
                f"تغییر نام پروژه ناموفق بود: {error}",
                f"Failed to rename project: {error}",
            ) from error

        self.project_path = str(new_path.resolve())
        self.project_name = new_name
        logger.info(f"Project renamed: {old_path.name} -> {new_path.name}")
        return self.project_path

    @staticmethod
    def is_project_file(path) -> bool:
        return str(path).lower().endswith(PROJECT_SUFFIX)
