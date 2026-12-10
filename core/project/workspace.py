"""WorkspaceStore — folder-based, multi-file LocForge projects.

A project is a self-contained folder so it can hold ANY number of
translatable files, each with its own independent translation state:

    <projects_root>/
        My_Game_ab12cd34/
            project.json                     ← project document
            files/
                <file_id>/original.bin       ← exact copy of the source bytes
                          metadata.json      ← FileMetadata + original path
                          translations.json  ← analyzed entries + translations
            exports/                         ← default output location

project.json:

    {
      "format": "locforge-workspace",
      "version": 1,
      "id": "ab12cd34",
      "name": "My Game",
      "created_at": "2026-...", "updated_at": "...",
      "active_file_id": "e1f2...",        ← last file being worked on
      "files": [
        {"id": "e1f2", "name": "menu.txt", "type": "txt", "size": 1234,
         "lines": 42, "encoding": "utf-8", "newline": "LF",
         "has_final_newline": true, "status": "ready",
         "added_at": "...", "analyzed_at": "...",
         "original_path": "C:/.../menu.txt",
         "stats": {"total": 30, "translated": 12, "failed": 0,
                   "pending": 18, "percent": 40.0}}
      ]
    }

Every mutation writes through to disk immediately (small JSON files, cheap)
so a crash or restart can never lose more than the last line. The store is
UI-agnostic and thread-safe for the registry-style operations it performs.
"""

import json
import re
import shutil
import threading
import uuid
import zlib
import base64
from datetime import datetime
from pathlib import Path

from core.formats.encoding_detector import decode_bytes
from core.formats.file_metadata import FileMetadata
from core.formats.txt_parser import TXTParser
from core.translation.text_analyzer import TextAnalyzer
from core.utils.exceptions import LocForgeError, ProjectError
from core.utils.logger import get_logger

logger = get_logger("locforge.workspace")

WORKSPACE_FORMAT = "locforge-workspace"
WORKSPACE_VERSION = 1
PROJECT_DOC = "project.json"
FILE_LOCK = threading.Lock()

_INVALID_NAME_CHARS = '<>:"/\\|?*'


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _short_id():
    return uuid.uuid4().hex[:8]


def slugify(name: str) -> str:
    """Windows-safe folder slug from a project name."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", (name or "").strip())
    cleaned = re.sub(r"\s+", "_", cleaned).strip("._ ")
    return cleaned or "project"


class WorkspaceStore:
    """Create / open / persist folder-based multi-file projects."""

    def __init__(self, settings=None, projects_root=None):
        self.settings = settings
        self._root_override = projects_root
        self._parser = TXTParser()
        self._analyzer = TextAnalyzer()

    # ------------------------------------------------------------ paths
    def projects_root(self) -> Path:
        """The configurable root folder that holds every workspace project."""
        from core.utils.paths import data_dir

        if self._root_override:
            path = Path(self._root_override)
        elif self.settings is not None:
            configured = str(self.settings.get("projects_root", "") or "")
            path = Path(configured) if configured else data_dir() / "Projects"
        else:
            path = data_dir() / "Projects"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def project_dir(self, project_path) -> Path:
        """Accept a project folder OR its project.json; return the folder."""
        path = Path(project_path)
        if path.is_file() and path.name == PROJECT_DOC:
            return path.parent
        return path

    def project_doc_path(self, project_path) -> Path:
        return self.project_dir(project_path) / PROJECT_DOC

    # ------------------------------------------------------- document io
    def read_document(self, project_path) -> dict:
        doc_path = self.project_doc_path(project_path)
        if not doc_path.exists():
            raise ProjectError(
                f"فایل پروژه پیدا نشد: {doc_path}",
                f"Project document not found: {doc_path}",
            )
        try:
            document = json.loads(doc_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as error:
            raise ProjectError(
                f"پروژه قابل خواندن نیست ({doc_path.name}): {error}",
                f"Cannot read project document: {error}",
            ) from error
        if document.get("format") != WORKSPACE_FORMAT:
            raise ProjectError(
                "این پوشه یک پروژه LocForge نیست.",
                "Not a LocForge workspace project.",
            )
        return document

    def write_document(self, project_path, document: dict) -> Path:
        doc_path = self.project_doc_path(project_path)
        document["updated_at"] = _now()
        try:
            with FILE_LOCK:
                doc_path.parent.mkdir(parents=True, exist_ok=True)
                tmp = doc_path.with_suffix(".json.tmp")
                tmp.write_text(
                    json.dumps(document, ensure_ascii=False, indent=1),
                    encoding="utf-8",
                )
                tmp.replace(doc_path)
        except OSError as error:
            raise ProjectError(
                f"ذخیره پروژه ناموفق بود: {error}",
                f"Failed to save project document: {error}",
            ) from error
        return doc_path

    # ------------------------------------------------------------ create
    def create_project(self, name: str, description: str = "") -> dict:
        """Create a project folder with ONLY a name — nothing else required."""
        name = (name or "").strip()
        if not name:
            raise ProjectError("نام پروژه الزامی است.", "Project name is required.")
        if any(ch in name for ch in _INVALID_NAME_CHARS):
            raise ProjectError(
                f"نام پروژه نمی‌تواند این کاراکترها را داشته باشد: {_INVALID_NAME_CHARS}",
                "Project name contains invalid characters.",
            )

        root = self.projects_root()
        folder = None
        for _ in range(50):
            candidate = root / f"{slugify(name)}_{_short_id()}"
            if not candidate.exists():
                folder = candidate
                break
        if folder is None:
            raise ProjectError(
                "ساخت پوشه پروژه ناموفق بود (نام تکراری).",
                "Could not allocate a unique project folder.",
            )

        (folder / "files").mkdir(parents=True, exist_ok=True)
        (folder / "exports").mkdir(parents=True, exist_ok=True)

        document = {
            "format": WORKSPACE_FORMAT,
            "version": WORKSPACE_VERSION,
            "id": _short_id(),
            "name": name,
            "description": description or "",
            "created_at": _now(),
            "updated_at": _now(),
            "active_file_id": None,
            "files": [],
        }
        self.write_document(folder, document)
        logger.info(f"Workspace project created: {folder}")
        return {"dir": str(folder.resolve()), "document": document}

    # ------------------------------------------------------------- files
    def _stats(self, entries) -> dict:
        total = len(entries)
        translated = sum(1 for e in entries if e.get("status") == "translated")
        failed = sum(1 for e in entries if e.get("status") == "failed")
        pending = total - translated - failed
        percent = round(translated / total * 100, 1) if total else 0.0
        return {
            "total": total,
            "translated": translated,
            "failed": failed,
            "pending": pending,
            "percent": percent,
        }

    def add_file(self, project_path, source_path: str, encoding=None) -> dict:
        """Copy a text file into the project, analyze it and persist.

        The original bytes are stored untouched (original.bin); analysis
        happens immediately so the file is ready to translate.
        """
        document = self.read_document(project_path)
        folder = self.project_dir(project_path)

        src = Path(source_path)
        if not src.exists() or not src.is_file():
            raise LocForgeError(
                f"فایل پیدا نشد: {src}", f"File not found: {src}"
            )

        # Prevent adding the same file twice (by exact resolved path).
        resolved = str(src.resolve())
        for existing in document["files"]:
            if existing.get("original_path") == resolved:
                raise LocForgeError(
                    f"فایل «{existing['name']}» از قبل در پروژه وجود دارد.",
                    "This file is already part of the project.",
                )

        try:
            raw = src.read_bytes()
        except OSError as error:
            raise LocForgeError(
                f"خواندن فایل ناموفق بود: {error}", f"Failed to read file: {error}"
            ) from error

        file_id = uuid.uuid4().hex[:12]
        file_dir = folder / "files" / file_id
        file_dir.mkdir(parents=True, exist_ok=True)
        (file_dir / "original.bin").write_bytes(raw)

        try:
            content, used_encoding = decode_bytes(raw, encoding)
        except ValueError as error:
            shutil.rmtree(file_dir, ignore_errors=True)
            raise LocForgeError(str(error), str(error)) from error

        lines = content.splitlines(keepends=True)
        line_endings = []
        seen = set()
        for line in lines:
            if line.endswith("\r\n"):
                ending = "CRLF"
            elif line.endswith("\n"):
                ending = "LF"
            elif line.endswith("\r"):
                ending = "CR"
            else:
                ending = "NONE"
            line_endings.append(ending)
            if ending != "NONE":
                seen.add(ending)

        if "CRLF" in seen and ("LF" in seen or "CR" in seen):
            newline = "MIXED"
        elif len(seen) == 1:
            newline = next(iter(seen))
        elif "LF" in seen:
            newline = "LF"
        else:
            newline = "NONE"

        has_final_newline = bool(lines) and line_endings[-1] != "NONE"
        empty_lines = sum(1 for line in lines if not line.strip())

        metadata = FileMetadata(
            name=src.name,
            size=len(raw),
            line_count=len(lines),
            encoding=used_encoding,
            newline=newline,
            has_final_newline=has_final_newline,
            path=resolved,
            mixed_newlines=(newline == "MIXED"),
            empty_lines=empty_lines,
        )

        analysis = self._analyzer.analyze(content, line_endings)
        entries = [e.to_dict() for e in analysis["entries"]]

        self._write_metadata(file_dir, metadata)
        self._write_translations(file_dir, entries)

        entry = {
            "id": file_id,
            "name": src.name,
            "type": (src.suffix.lower().lstrip(".") or "txt"),
            "size": len(raw),
            "lines": len(lines),
            "translatable": analysis["translatable_count"],
            "encoding": used_encoding,
            "newline": newline,
            "has_final_newline": has_final_newline,
            "original_path": resolved,
            "status": "ready",
            "added_at": _now(),
            "analyzed_at": _now(),
            "stats": self._stats(entries),
        }
        document["files"].append(entry)
        if not document.get("active_file_id"):
            document["active_file_id"] = file_id
        self.write_document(folder, document)

        logger.info(
            f"File added to project: {src.name} ({analysis['translatable_count']} segments)"
        )
        return {"file": entry, "content": content, "entries": entries,
                "metadata": metadata, "line_endings": line_endings}

    def read_file_data(self, project_path, file_id: str) -> dict:
        """Load one project file: content + entries + metadata."""
        document = self.read_document(project_path)
        folder = self.project_dir(project_path)
        entry = self._find_entry(document, file_id)

        file_dir = folder / "files" / file_id
        bin_path = file_dir / "original.bin"
        if not bin_path.exists():
            raise ProjectError(
                f"محتوای اصلی فایل «{entry['name']}» در پروژه پیدا نشد.",
                "Stored original content is missing.",
            )

        raw = bin_path.read_bytes()
        metadata = self._read_metadata(file_dir)
        metadata_dict = metadata.to_dict() if isinstance(metadata, FileMetadata) else dict(metadata)
        encoding = metadata_dict.get("encoding", entry.get("encoding", "utf-8"))
        try:
            content, used_encoding = decode_bytes(raw, encoding)
        except ValueError as error:
            raise ProjectError(str(error), str(error)) from error

        entries = self._read_translations(file_dir)
        line_endings = self._line_endings(content)
        return {
            "file": entry,
            "content": content,
            "entries": entries,
            "metadata": metadata_dict,
            "line_endings": line_endings,
        }

    def save_file_translations(self, project_path, file_id: str, entries) -> dict:
        """Persist translations of one file + refresh its stats in project.json."""
        document = self.read_document(project_path)
        folder = self.project_dir(project_path)
        entry = self._find_entry(document, file_id)

        plain = []
        for e in entries:
            data = dict(e)
            data.pop("protected_text", None)
            plain.append(data)

        file_dir = folder / "files" / file_id
        self._write_translations(file_dir, plain)

        entry["stats"] = self._stats(plain)
        entry["status"] = "ready"
        entry["analyzed_at"] = _now()
        self.write_document(folder, document)
        return {"file": entry, "stats": entry["stats"]}

    def refresh_file_metadata(self, project_path, file_id: str, metadata: FileMetadata) -> dict:
        """Update stored metadata (used after a manual encoding reload)."""
        document = self.read_document(project_path)
        folder = self.project_dir(project_path)
        entry = self._find_entry(document, file_id)
        file_dir = folder / "files" / file_id

        self._write_metadata(file_dir, metadata)
        entry.update({
            "size": metadata.size,
            "lines": metadata.line_count,
            "encoding": metadata.encoding,
            "newline": metadata.newline,
            "has_final_newline": metadata.has_final_newline,
        })
        self.write_document(folder, document)
        return entry

    def reanalyze_file(self, project_path, file_id: str, encoding=None) -> dict:
        """Re-run analysis; translations on matching lines are preserved.

        A line keeps its translation when the stored entry has the same
        line number AND identical original text — everything else resets
        to pending. Returns the fresh entry list.
        """
        data = self.read_file_data(project_path, file_id)
        content = data["content"]
        old_entries = {e["line_number"]: e for e in data["entries"]}
        analysis = self._analyzer.analyze(content, data["line_endings"])

        merged = []
        for entry in analysis["entries"]:
            d = entry.to_dict()
            previous = old_entries.get(entry.line_number)
            if (
                previous
                and previous.get("original") == entry.original
                and previous.get("status") == "translated"
            ):
                d["translated"] = previous.get("translated", "")
                d["status"] = "translated"
                d["error"] = previous.get("error", "")
            merged.append(d)

        folder = self.project_dir(project_path)
        self._write_translations(folder / "files" / file_id, merged)
        document = self.read_document(project_path)
        entry_doc = self._find_entry(document, file_id)
        entry_doc["stats"] = self._stats(merged)
        entry_doc["analyzed_at"] = _now()
        entry_doc["translatable"] = len(merged)
        self.write_document(folder, document)
        return {"entries": merged, "file": entry_doc}

    def reload_file_encoding(self, project_path, file_id: str, encoding: str) -> dict:
        """Re-decode the stored bytes with a manual encoding + re-analyze.

        Existing translations survive when the re-decoded line text is
        identical to what was translated before.
        """
        document = self.read_document(project_path)
        folder = self.project_dir(project_path)
        entry = self._find_entry(document, file_id)

        file_dir = folder / "files" / file_id
        raw = (file_dir / "original.bin").read_bytes()
        old_entries = {e["line_number"]: e for e in self._read_translations(file_dir)}

        try:
            content, used_encoding = decode_bytes(raw, encoding)
        except ValueError as error:
            raise LocForgeError(str(error), str(error)) from error

        line_endings = self._line_endings(content)
        lines = content.splitlines(keepends=True)
        metadata = FileMetadata(
            name=entry["name"],
            size=len(raw),
            line_count=len(lines),
            encoding=used_encoding,
            newline=entry.get("newline", "LF"),
            has_final_newline=bool(lines) and line_endings[-1] != "NONE",
            path=entry.get("original_path", ""),
            empty_lines=sum(1 for line in lines if not line.strip()),
        )

        analysis = self._analyzer.analyze(content, line_endings)
        merged = []
        for e in analysis["entries"]:
            d = e.to_dict()
            previous = old_entries.get(e.line_number)
            if (
                previous
                and previous.get("original") == e.original
                and previous.get("status") == "translated"
            ):
                d["translated"] = previous.get("translated", "")
                d["status"] = "translated"
                d["error"] = previous.get("error", "")
            merged.append(d)

        self._write_metadata(file_dir, metadata)
        self._write_translations(file_dir, merged)

        entry.update({
            "size": len(raw),
            "lines": len(lines),
            "encoding": used_encoding,
            "has_final_newline": metadata.has_final_newline,
            "translatable": len(merged),
            "analyzed_at": _now(),
            "stats": self._stats(merged),
        })
        self.write_document(folder, document)

        return {
            "content": content,
            "entries": merged,
            "metadata": metadata,
            "line_endings": line_endings,
            "file": entry,
        }

    def remove_file(self, project_path, file_id: str) -> dict:
        """Delete a project file AND all its translations (with confirm in UI)."""
        document = self.read_document(project_path)
        folder = self.project_dir(project_path)
        entry = self._find_entry(document, file_id)

        shutil.rmtree(folder / "files" / file_id, ignore_errors=True)
        document["files"] = [f for f in document["files"] if f["id"] != file_id]
        if document.get("active_file_id") == file_id:
            document["active_file_id"] = (
                document["files"][0]["id"] if document["files"] else None
            )
        self.write_document(folder, document)
        logger.info(f"File removed from project: {entry['name']}")
        return {"removed": entry["name"], "files": document["files"],
                "active_file_id": document.get("active_file_id")}

    # ------------------------------------------------- project operations
    def set_active_file(self, project_path, file_id):
        document = self.read_document(project_path)
        if file_id is not None:
            self._find_entry(document, file_id)
        document["active_file_id"] = file_id
        self.write_document(self.project_dir(project_path), document)
        return document

    def rename_project(self, project_path, new_name: str) -> dict:
        new_name = (new_name or "").strip()
        if not new_name:
            raise ProjectError("نام جدید نمی‌تواند خالی باشد.", "Empty project name.")
        if any(ch in new_name for ch in _INVALID_NAME_CHARS):
            raise ProjectError(
                f"نام پروژه نمی‌تواند این کاراکترها را داشته باشد: {_INVALID_NAME_CHARS}",
                "Project name contains invalid characters.",
            )
        document = self.read_document(project_path)
        document["name"] = new_name
        self.write_document(self.project_dir(project_path), document)
        return document

    def delete_project(self, project_path) -> None:
        folder = self.project_dir(project_path)
        if folder.exists():
            shutil.rmtree(folder, ignore_errors=True)
        logger.info(f"Workspace project deleted: {folder}")

    def duplicate_project(self, project_path, new_name: str) -> dict:
        """«Save as» — full independent copy of the project folder."""
        document = self.read_document(project_path)
        folder = self.project_dir(project_path)
        root = self.projects_root()

        target = None
        for _ in range(50):
            candidate = root / f"{slugify(new_name or document['name'])}_{_short_id()}"
            if not candidate.exists():
                target = candidate
                break
        if target is None:
            raise ProjectError("ساخت کپی پروژه ناموفق بود.", "Could not allocate folder.")

        shutil.copytree(folder, target)
        document = self.read_document(target)
        document["name"] = new_name or (document["name"] + " (کپی)")
        document["id"] = _short_id()
        document["created_at"] = _now()
        self.write_document(target, document)
        return {"dir": str(target.resolve()), "document": document}

    # ------------------------------------------------------------- export
    def imports_dir(self, project_path) -> Path:
        path = self.project_dir(project_path) / "files"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def import_content(self, project_path, file_name: str, content: str,
                       metadata: FileMetadata, entries) -> dict:
        """Register an in-memory file (legacy import) as a project file.

        ``entries`` are dicts possibly carrying translations; they are
        stored as-is (minus the derived ``protected_text``).
        """
        document = self.read_document(project_path)
        folder = self.project_dir(project_path)

        file_id = uuid.uuid4().hex[:12]
        file_dir = folder / "files" / file_id
        file_dir.mkdir(parents=True, exist_ok=True)

        from core.formats.encoding_detector import encode_text

        raw = encode_text(content, metadata.encoding)
        (file_dir / "original.bin").write_bytes(raw)

        plain = []
        for e in entries:
            data = dict(e)
            data.pop("protected_text", None)
            plain.append(data)

        self._write_metadata(file_dir, metadata)
        self._write_translations(file_dir, plain)

        entry = {
            "id": file_id,
            "name": file_name,
            "type": "txt",
            "size": len(raw),
            "lines": metadata.line_count,
            "translatable": len(plain),
            "encoding": metadata.encoding,
            "newline": metadata.newline,
            "has_final_newline": metadata.has_final_newline,
            "original_path": metadata.path or "",
            "status": "ready",
            "added_at": _now(),
            "analyzed_at": _now(),
            "stats": self._stats(plain),
        }
        document["files"].append(entry)
        if not document.get("active_file_id"):
            document["active_file_id"] = file_id
        self.write_document(folder, document)
        return {"file": entry, "content": content, "entries": plain,
                "metadata": metadata.to_dict(), "line_endings": self._line_endings(content)}

    # ------------------------------------------------------------- export
    def exports_dir(self, project_path) -> Path:
        path = self.project_dir(project_path) / "exports"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def record_export(self, project_path, file_id: str, output_path: str) -> dict:
        document = self.read_document(project_path)
        entry = self._find_entry(document, file_id)
        entry["last_export"] = {"path": str(output_path), "at": _now()}
        self.write_document(self.project_dir(project_path), document)
        return entry

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _find_entry(document: dict, file_id: str) -> dict:
        for entry in document.get("files", []):
            if entry["id"] == file_id:
                return entry
        raise LocForgeError(
            "این فایل در پروژه پیدا نشد.", "File not found in project."
        )

    @staticmethod
    def _line_endings(content: str) -> list:
        endings = []
        for line in content.splitlines(keepends=True):
            if line.endswith("\r\n"):
                endings.append("CRLF")
            elif line.endswith("\n"):
                endings.append("LF")
            elif line.endswith("\r"):
                endings.append("CR")
            else:
                endings.append("NONE")
        return endings

    @staticmethod
    def _write_metadata(file_dir: Path, metadata) -> None:
        data = metadata.to_dict() if isinstance(metadata, FileMetadata) else dict(metadata)
        with FILE_LOCK:
            (file_dir / "metadata.json").write_text(
                json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8"
            )

    @staticmethod
    def _read_metadata(file_dir: Path) -> FileMetadata:
        path = file_dir / "metadata.json"
        data = {}
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                data = {}
        return FileMetadata.from_dict(data)

    @staticmethod
    def _write_translations(file_dir: Path, entries) -> None:
        with FILE_LOCK:
            tmp = file_dir / "translations.json.tmp"
            tmp.write_text(
                json.dumps({"version": 1, "entries": entries}, ensure_ascii=False, indent=1),
                encoding="utf-8",
            )
            tmp.replace(file_dir / "translations.json")

    @staticmethod
    def _read_translations(file_dir: Path) -> list:
        """Read translations.json — or raise a typed error on corruption.

        LF-BUG-007: a corrupt/unreadable file is NEVER silently loaded as
        zero entries (that let re-analysis or an AI run overwrite a damaged
        but recoverable translation store). The caller surfaces the error
        so the user can recover instead of losing data.
        """
        path = file_dir / "translations.json"
        if not path.exists():
            return []
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as error:
            raise ProjectError(
                f"فایل ترجمه‌ها خراب یا خوانا نیست: {path} — برای جلوگیری از از دست رفتن ترجمه‌ها، "
                "پروژه باز نشد. فایل translations.json را بازیابی یا دستی بررسی کن.",
                f"translations.json is corrupt or unreadable ({path}); refusing to load as empty.",
            ) from error
        # Schema check: the root must be a dict carrying an entries list.
        if not isinstance(document, dict) or not isinstance(document.get("entries"), list):
            raise ProjectError(
                f"ساختار فایل ترجمه‌ها معتبر نیست: {path} — پروژه باز نشد تا داده‌ها از بین نروند.",
                f"translations.json has an unexpected structure ({path}); refusing to load.",
            )
        return [dict(e) for e in document["entries"]]
