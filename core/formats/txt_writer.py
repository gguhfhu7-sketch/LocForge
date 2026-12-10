"""Faithful TXT reconstruction.

The writer is the heart of requirement "بازسازی و خروجی فایل":

- Only translated lines change; everything else is copied byte-identically.
- Per-line original endings (CRLF/LF/CR) are restored, so mixed files stay
  mixed exactly like the source.
- Leading/trailing whitespace (indent) captured by the analyzer is put back.
- The final-newline state of the source is preserved automatically.
- Encoding (including BOM variants) round-trips through encode_text().
- The result is always *validated* before it is handed to the caller:
  identical line count, same endings, encodable text. A defective output is
  never returned as final.
"""

import re

from core.formats.encoding_detector import encode_text, can_encode
from core.formats.file_metadata import FileMetadata
from core.formats.text_entry import LINE_ENDINGS
from core.utils.exceptions import ExportError

# Placeholder tokens that must never leak into the final file.
_TOKEN_PATTERN = re.compile(r"__LF_PH_\d+__")


class TXTWriter:

    def reconstruct(self, content: str, line_endings, entries, encoding: str = "utf-8"):
        """Rebuild the full file text from the original content + entries.

        ``entries`` is any iterable of objects (dicts or TextEntry) with:
        line_number (1-based), translated (str), status, original.

        Returns the reconstructed text (no encoding applied yet).
        """
        original_lines = content.splitlines(keepends=True)
        output = list(original_lines)

        for entry in entries:
            if isinstance(entry, dict):
                line_number = entry.get("line_number")
                translated = entry.get("translated") or ""
                status = entry.get("status", "")
            else:
                line_number = entry.line_number
                translated = entry.translated or ""
                status = entry.status

            if not translated or status != "translated":
                continue  # untouched lines stay byte-identical

            index = line_number - 1
            if index < 0 or index >= len(original_lines):
                raise ExportError(
                    f"شماره خط نامعتبر برای بازسازی: {line_number}",
                    f"Invalid line number for reconstruction: {line_number}",
                )

            original_line = original_lines[index]

            # Recover this line's exact ending.
            if original_line.endswith("\r\n"):
                ending = "\r\n"
            elif original_line.endswith("\n"):
                ending = "\n"
            elif original_line.endswith("\r"):
                ending = "\r"
            else:
                ending = ""

            # Split the original line into text + ending.
            original_text = original_line[: len(original_line) - len(ending)]

            # Preserve leading whitespace captured from the original line
            # (game scripts often use indentation as structure).
            indent_match = re.match(r"^[ \t\f\v]*", original_text)
            indent = indent_match.group(0) if indent_match else ""

            if isinstance(entry, dict):
                indent = entry.get("indent") if entry.get("indent") is not None else indent
                trailing = entry.get("trailing") or ""
            else:
                indent = entry.indent if entry.indent is not None else indent
                trailing = entry.trailing or ""

            new_line = f"{indent}{translated}{trailing}{ending}"
            output[index] = new_line

        return "".join(output)

    def validate(self, content: str, reconstructed: str, entries, encoding: str):
        """Final safety net before writing anything to disk.

        Raises ExportError with a Persian message when reconstruction is
        unsafe. Returns a summary dict on success.
        """
        original_lines = content.splitlines(keepends=True)
        output_lines = reconstructed.splitlines(keepends=True)

        problems = []

        if len(original_lines) != len(output_lines):
            problems.append(
                f"تعداد خطوط تغییر کرده است: اصلی {len(original_lines)}، خروجی {len(output_lines)}"
            )

        # Every translated segment must actually appear in the output line.
        for entry in entries:
            status = entry.get("status") if isinstance(entry, dict) else entry.status
            if status != "translated":
                continue
            line_number = entry.get("line_number") if isinstance(entry, dict) else entry.line_number
            translated = entry.get("translated") if isinstance(entry, dict) else entry.translated
            index = line_number - 1
            if 0 <= index < len(output_lines):
                if translated not in output_lines[index]:
                    problems.append(f"ترجمه خط {line_number} در خروجی یافت نشد.")

        # Placeholder tokens must never leak into the output.
        leaked = _TOKEN_PATTERN.findall(reconstructed)
        if leaked:
            problems.append(
                f"{len(leaked)} توکن محافظت‌شده در خروجی باقی مانده است (نشت Placeholder)."
            )

        # The target encoding must be able to represent the whole output.
        unencodable = can_encode(reconstructed, encoding)
        if unencodable:
            sample = ", ".join(repr(c) for c in unencodable[:5])
            problems.append(
                f"کدگذاری '{encoding}' نمی‌تواند برخی کاراکترها را ذخیره کند: {sample}"
            )

        if problems:
            raise ExportError(
                "اعتبارسنجی خروجی ناموفق بود: " + " | ".join(problems),
                "Output validation failed: " + " | ".join(problems),
            )

        changed = sum(
            1
            for a, b in zip(original_lines, output_lines)
            if a != b
        )
        return {
            "line_count": len(output_lines),
            "changed_lines": changed,
            "encoding": encoding,
        }

    def build(self, content: str, line_endings, entries, encoding: str = "utf-8"):
        """reconstruct() + validate() → returns (bytes, summary)."""
        reconstructed = self.reconstruct(content, line_endings, entries)
        summary = self.validate(content, reconstructed, entries, encoding)
        data = encode_text(reconstructed, encoding)
        return data, summary, reconstructed

    def write_file(self, output_path, data: bytes):
        """Atomic write: temp file first, then replace — an interrupted save
        never leaves a half-written file behind."""
        from pathlib import Path

        path = Path(output_path)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
        return str(path.resolve())
