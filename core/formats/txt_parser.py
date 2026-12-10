"""TXT file parser.

Reads the file as bytes, detects encoding/newlines and returns everything
needed later for a faithful reconstruction:

- ``content``: decoded text (BOM removed)
- ``lines``: lines WITH their own endings (mixed CRLF/LF supported)
- ``line_endings``: the exact ending of every line
- ``metadata``: FileMetadata

Bug fixes vs. the original parser:
- Encoding fallback now covers codepages (cp1256/cp1252/...) — the old
  version returned ``None`` and refused the file.
- Newline detection no longer mislabels mixed-ending files and records
  per-line endings.
- ``utf-8-sig``/``utf-16`` BOM bytes are round-tripped on export.
- Manual encoding override supported.
"""

from pathlib import Path

from core.formats.encoding_detector import decode_bytes
from core.formats.file_metadata import FileMetadata
from core.utils.exceptions import FileLoadError


class TXTParser:

    extensions = [".txt"]

    def read_file(self, file_path, encoding: str = None):
        path = Path(file_path)

        if not path.exists():
            raise FileLoadError("فایل وجود ندارد.", "File does not exist.")
        if not path.is_file():
            raise FileLoadError("مسیر انتخاب‌شده یک فایل نیست.", "Selected path is not a file.")
        if path.suffix.lower() not in self.extensions:
            raise FileLoadError(
                "فرمت فایل پشتیبانی نمی‌شود؛ فقط TXT در این نسخه.",
                "Unsupported file format; only TXT is supported in this version.",
            )

        try:
            raw_data = path.read_bytes()
        except OSError as error:
            raise FileLoadError(
                f"خواندن فایل ناموفق بود: {error}", f"Failed to read file: {error}"
            ) from error

        try:
            content, used_encoding = decode_bytes(raw_data, encoding)
        except ValueError as error:
            raise FileLoadError(str(error), str(error)) from error

        lines = content.splitlines(keepends=True)

        # Per-line endings: files may mix CRLF and LF.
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
                ending = "NONE"  # last line without a newline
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
            name=path.name,
            size=len(raw_data),
            line_count=len(lines),
            encoding=used_encoding,
            newline=newline,
            has_final_newline=has_final_newline,
            path=str(path.resolve()),
            mixed_newlines=(newline == "MIXED"),
            empty_lines=empty_lines,
        )

        return {
            "content": content,
            "lines": lines,
            "line_endings": line_endings,
            "metadata": metadata,
            "original_bytes": raw_data,
            "path": str(path.resolve()),
        }
