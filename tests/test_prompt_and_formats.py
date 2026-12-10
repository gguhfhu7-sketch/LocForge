"""PromptBuilder + format registry + metadata tests."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.translation.prompt_builder import DEFAULT_SYSTEM_PROMPT, PromptBuilder


class TestPromptBuilder:
    def test_numbered_lines_format(self):
        pb = PromptBuilder()
        prompt = pb.build_user_prompt(["Hello __LF_PH_0__", "Second line"])
        assert "[1] Hello __LF_PH_0__" in prompt
        assert "[2] Second line" in prompt

    def test_build_messages_roles(self):
        pb = PromptBuilder()
        messages = pb.build_messages(["x"])
        assert messages[0]["role"] == "system"
        assert messages[1]["role"] == "user"
        assert "[1] x" in messages[1]["content"]

    def test_default_prompt_forbids_token_changes(self):
        # the hard rule that protects game placeholders must stay in the prompt
        assert "__LF_PH_0__" in DEFAULT_SYSTEM_PROMPT
        assert PromptBuilder().system_prompt == DEFAULT_SYSTEM_PROMPT

    def test_custom_system_prompt(self):
        pb = PromptBuilder("پرامپت سفارشی")
        assert pb.build_messages(["x"])[0]["content"] == "پرامپت سفارشی"

    def test_empty_custom_prompt_ignored(self):
        pb = PromptBuilder("اصلی")
        pb.set_system_prompt("   ")
        assert pb.system_prompt == "اصلی"


class TestFormatDetector:
    def test_txt_supported(self, tmp_path):
        from core.formats.format_detector import FormatDetector

        fd = FormatDetector()
        f = tmp_path / "game.txt"
        f.write_text("hello", encoding="utf-8")
        assert fd.is_supported(str(f)) is True
        assert fd.detect_format(str(f)) == "txt"
        assert fd.get_parser(str(f)) is not None

    def test_unknown_extension_not_supported(self, tmp_path):
        from core.formats.format_detector import FormatDetector

        fd = FormatDetector()
        f = tmp_path / "data.xyz"
        f.write_text("?", encoding="utf-8")
        assert fd.is_supported(str(f)) is False
        assert fd.get_parser(str(f)) is None

    def test_register_new_format(self, tmp_path):
        from core.formats.format_detector import FormatDetector
        from core.formats.txt_parser import TXTParser

        fd = FormatDetector()
        fd.register_format(".cfg", TXTParser)
        assert ".cfg" in fd.supported_extensions()
        assert fd.get_parser(str(tmp_path / "x.cfg")) is not None


class TestFileMetadata:
    def test_roundtrip_ignores_unknown_keys(self):
        from core.formats.file_metadata import FileMetadata

        meta = FileMetadata(name="a.txt", size=10, line_count=3, encoding="cp1252", newline="CRLF")
        data = meta.to_dict()
        data["future_field"] = True  # forward compatibility
        restored = FileMetadata.from_dict(data)
        assert restored.encoding == "cp1252"
        assert restored.newline == "CRLF"
        assert not hasattr(restored, "future_field")

    def test_defaults(self):
        from core.formats.file_metadata import FileMetadata

        meta = FileMetadata()
        assert meta.encoding == "utf-8"
        assert meta.has_final_newline is False
