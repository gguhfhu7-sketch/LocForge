"""Unit tests: file reconstruction (بازسازی فایل، حفظ Newline و ساختار)."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.formats.txt_writer import TXTWriter
from core.utils.exceptions import ExportError


@pytest.fixture
def writer():
    return TXTWriter()


def _entries(translated_map):
    """translated_map: {line_number: (translated, indent, trailing)}"""
    entries = []
    for index, (line_number, (translated, indent, trailing)) in enumerate(
        translated_map.items(), start=1
    ):
        entries.append(
            {
                "id": index,
                "line_number": line_number,
                "original": "x",
                "indent": indent,
                "trailing": trailing,
                "translated": translated,
                "status": "translated",
                "placeholders": [],
            }
        )
    return entries


class TestReconstruct:
    def test_only_translated_lines_change(self, writer):
        content = "one\ntwo\nthree\n"
        entries = _entries({2: ("دو", "", "")})
        result = writer.reconstruct(content, [], entries)
        lines = result.splitlines(keepends=True)
        assert lines == ["one\n", "دو\n", "three\n"]

    def test_line_order_strictly_preserved(self, writer):
        content = "A\nB\nC\nD\nE\n"
        entries = _entries({4: ("چهارم", "", ""), 1: ("اول", "", "")})
        result = writer.reconstruct(content, [], entries)
        lines = result.splitlines(keepends=True)
        assert lines == ["اول\n", "B\n", "C\n", "چهارم\n", "E\n"]

    def test_empty_lines_untouched(self, writer):
        content = "text\n\n\ntext2\n"
        entries = _entries({1: ("متن", "", "")})
        result = writer.reconstruct(content, [], entries)
        assert result == "متن\n\n\ntext2\n"

    def test_mixed_newlines_preserved_per_line(self, writer):
        content = "one\r\ntwo\nthree\r\nfour"
        entries = _entries({2: ("دو", "", ""), 4: ("چهار", "", "")})
        result = writer.reconstruct(content, [], entries)
        lines = result.splitlines(keepends=True)
        assert lines[0] == "one\r\n"
        assert lines[1] == "دو\n"
        assert lines[2] == "three\r\n"
        assert lines[3] == "چهار"

    def test_indent_and_trailing_restored(self, writer):
        content = "    Hello World  \n"
        entries = _entries({1: ("سلام دنیا", "    ", "  ")})
        result = writer.reconstruct(content, [], entries)
        assert result == "    سلام دنیا  \n"

    def test_indent_recovered_from_original_when_missing(self, writer):
        content = "\tTabbed text\n"
        entries = [{"id": 1, "line_number": 1, "original": "x",
                    "indent": None, "trailing": "",
                    "translated": "متن", "status": "translated"}]
        result = writer.reconstruct(content, [], entries)
        assert result == "\tمتن\n"

    def test_final_newline_state_preserved(self, writer):
        # source WITHOUT final newline → output without
        content = "one\ntwo"
        entries = _entries({1: ("یک", "", "")})
        assert writer.reconstruct(content, [], entries) == "یک\ntwo"

        # source WITH final newline → output with
        content = "one\ntwo\n"
        assert writer.reconstruct(content, [], entries) == "یک\ntwo\n"

    def test_no_translations_returns_original(self, writer):
        content = "one\ntwo\n"
        result = writer.reconstruct(content, [], [])
        assert result == content

    def test_invalid_line_number_raises(self, writer):
        content = "one\n"
        entries = _entries({99: ("دور", "", "")})
        with pytest.raises(ExportError):
            writer.reconstruct(content, [], entries)


class TestValidation:
    def test_validation_catches_line_count_change(self, writer):
        content = "one\ntwo\n"
        # simulate a corrupted reconstruction (extra line)
        with pytest.raises(ExportError):
            writer.validate(content, "one\ntwo\nEXTRA\n", [], "utf-8")

    def test_validation_catches_token_leak(self, writer):
        content = "Hello {NAME}\n"
        reconstructed = "سلام __LF_PH_0__\n"
        with pytest.raises(ExportError) as exc:
            writer.validate(content, reconstructed, [], "utf-8")
        assert "توکن" in str(exc.value.message_fa)

    def test_validation_catches_unencodable(self, writer):
        content = "سلام\n"
        with pytest.raises(ExportError):
            writer.validate(content, "سلام\n", [], "cp1252")

    def test_validation_success_summary(self, writer):
        content = "one\ntwo\n"
        entries = _entries({1: ("یک", "", "")})
        summary = writer.validate(content, "یک\ntwo\n", entries, "utf-8")
        assert summary["line_count"] == 2
        assert summary["changed_lines"] == 1


class TestBuildAndWrite:
    def test_build_returns_valid_bytes(self, writer, tmp_path):
        content = "Hello {NAME}\n"
        entries = [
            {
                "id": 1, "line_number": 1, "original": "Hello {NAME}",
                "indent": "", "trailing": "",
                "translated": "سلام {NAME}", "status": "translated",
                "placeholders": [],
            }
        ]
        data, summary, text = writer.build(content, [], entries, "utf-8")
        assert data.decode("utf-8") == "سلام {NAME}\n"
        assert summary["changed_lines"] == 1

    def test_write_file_atomic_result(self, writer, tmp_path):
        target = tmp_path / "out.txt"
        written = writer.write_file(str(target), "سلام\n".encode("utf-8"))
        assert str(target) == written
        assert target.read_bytes() == "سلام\n".encode("utf-8")
        # no .tmp leftover
        assert not (tmp_path / "out.txt.tmp").exists()

    def test_utf8_bom_roundtrip_through_build(self, writer, tmp_path):
        # original had BOM → exported must have BOM again
        content = "Hello\n"
        data, _, _ = writer.build(content, [], [], "utf-8-sig")
        assert data.startswith(b"\xef\xbb\xbf")
