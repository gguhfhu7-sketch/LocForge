"""Export manager — reconstruction and final output.

Responsibilities:
1. Build the reconstructed file from the original content + translated
   entries (TXTWriter).
2. Validate it strictly BEFORE anything touches the disk (line count,
   endings, encodability, no leaked protection tokens).
3. Write with an atomic temp-file swap so a crash can never leave a
   partial file that looks final.
4. Produce a preview (first N lines + change statistics) for the UI.

The source file is never written to; the user always picks the output path.
"""

import time
from pathlib import Path

from core.formats.encoding_detector import encode_text
from core.formats.txt_writer import TXTWriter
from core.utils.exceptions import ExportError
from core.utils.logger import get_logger

logger = get_logger("locforge.export")

PREVIEW_LINE_LIMIT = 120


class ExportManager:

    def __init__(self):
        self.writer = TXTWriter()
        self.last_summary = None

    # --------------------------------------------------------- preview
    def build_preview(self, content: str, entries, encoding: str, limit=PREVIEW_LINE_LIMIT):
        """Reconstruct + validate + summarize without saving."""
        if content is None:
            raise ExportError(
                "فایلی برای خروجی گرفتن بارگذاری نشده است.",
                "No file is loaded.",
            )

        reconstructed = self.writer.reconstruct(content, [], entries)
        summary = self.writer.validate(content, reconstructed, entries, encoding)

        lines = reconstructed.splitlines(keepends=True)
        preview_lines = lines[:limit]
        # Trim line endings for display
        preview = "".join(preview_lines)
        truncated = len(lines) > limit

        self.last_summary = summary
        return {
            "summary": summary,
            "preview": preview,
            "truncated": truncated,
            "total_output_lines": len(lines),
        }

    # ------------------------------------------------------------ save
    def export_file(self, output_path, content: str, entries, encoding: str, source_path=None):
        """Full validation + atomic write. Returns summary dict."""
        if content is None:
            raise ExportError(
                "فایلی برای خروجی گرفتن بارگذاری نشده است.",
                "No file is loaded.",
            )

        output_path = Path(output_path)
        if source_path:
            try:
                if output_path.resolve() == Path(source_path).resolve():
                    raise ExportError(
                        "مسیر خروجی نباید همان فایل اصلی باشد؛ فایل اصلی هرگز بازنویسی نمی‌شود.",
                        "Output path must not be the source file.",
                    )
            except OSError:
                pass

        data, summary, reconstructed = self.writer.build(content, [], entries, encoding)

        try:
            written = self.writer.write_file(output_path, data)
        except OSError as error:
            raise ExportError(
                f"نوشتن فایل خروجی ناموفق بود: {error}",
                f"Failed to write output file: {error}",
            ) from error

        # Post-write verification: read back and compare bytes.
        try:
            readback = output_path.read_bytes()
        except OSError as error:
            raise ExportError(
                f"بازخوانی فایل خروجی ناموفق بود: {error}",
                f"Failed to read back output file: {error}",
            ) from error
        if readback != data:
            raise ExportError(
                "فایل خروجی پس از نوشتن با محتوای تولیدشده یکسان نیست؛ عملیات لغو شد.",
                "Output verification failed after write.",
            )

        summary.update(
            {
                "path": written,
                "size": len(data),
                "written_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
        )
        logger.info(
            f"Exported: {written} ({summary['changed_lines']} lines changed, "
            f"{summary['line_count']} total, encoding={encoding})"
        )
        self.last_summary = summary
        return summary

    # ------------------------------------------------------ validation
    def pre_save_check(self, content: str, entries, encoding: str) -> dict:
        """Cheap validation used by the UI before opening the save dialog."""
        try:
            self.writer.validate(
                content,
                self.writer.reconstruct(content, [], entries),
                entries,
                encoding,
            )
            return {"ok": True, "message": "اعتبارسنجی خروجی موفق بود."}
        except ExportError as error:
            return {"ok": False, "message": error.message_fa}

    @staticmethod
    def suggested_output_name(source_name: str) -> str:
        """game_strings.txt → game_strings_translated.txt"""
        p = Path(source_name or "output.txt")
        return f"{p.stem}_translated{p.suffix or '.txt'}"

    @staticmethod
    def encode_preview(content: str, encoding: str) -> int:
        """Returns the byte size the output would have in *encoding*."""
        return len(encode_text(content, encoding))
