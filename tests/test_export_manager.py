"""Unit tests: export manager (بازسازی و ذخیره فایل خروجی + حفظ ساختار)."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.export.export_manager import ExportManager
from core.translation.text_analyzer import TextAnalyzer
from core.translation.translation_manager import TranslationManager
from core.utils.exceptions import ExportError


GAME_FILE_CONTENT = (
    "WELCOME TO THE GAME\n"
    "\n"
    "Press START to continue.\n"
    "Player name: {PLAYER_NAME}\n"
    "Player health: {PLAYER_HP}\n"
    "You have collected %d coins.\n"
    "\n"
    "MISSION: Find the hidden key.\n"
    "Loading...\n"
    "GAME OVER"
)


def build_pipeline(content: str):
    analysis = TextAnalyzer().analyze(content)
    manager = TranslationManager()
    manager.load_entries(analysis["entries"])
    # keys are the ORIGINAL line text; translations must carry the
    # protection tokens for their placeholders
    translations = {
        "WELCOME TO THE GAME": "به بازی خوش آمدید",
        "Press START to continue.": "برای ادامه START را فشار بده.",
        "Player name: {PLAYER_NAME}": "نام بازیکن: __LF_PH_0__",
        "Player health: {PLAYER_HP}": "سلامت بازیکن: __LF_PH_0__",
        "You have collected %d coins.": "شما __LF_PH_0__ سکه جمع کردی.",
        "Progress: 50%% complete.": "پیشرفت: ۵۰__LF_PH_0__ کامل شده.",
        "MISSION: Find the hidden key.": "ماموریت: کلید پنهان را پیدا کن.",
        "Loading...": "در حال بارگذاری...",
        "GAME OVER": "پایان بازی",
    }
    for entry in manager.entries:
        text = translations.get(entry["original"])
        if text:
            manager.update_translation(entry["id"], text)
    return manager


@pytest.fixture
def exporter():
    return ExportManager()


def test_preview_validates_and_summarizes(exporter):
    manager = build_pipeline(GAME_FILE_CONTENT)
    preview = exporter.build_preview(GAME_FILE_CONTENT, manager.entries, "utf-8")
    assert preview["summary"]["line_count"] == 10
    assert preview["summary"]["changed_lines"] == 8
    assert "به بازی خوش آمدید" in preview["preview"]


def test_export_preserves_everything(exporter, tmp_path):
    manager = build_pipeline(GAME_FILE_CONTENT)
    out = tmp_path / "game_translated.txt"
    summary = exporter.export_file(str(out), GAME_FILE_CONTENT, manager.entries, "utf-8")

    original_lines = GAME_FILE_CONTENT.splitlines(keepends=True)
    output_lines = out.read_text(encoding="utf-8").splitlines(keepends=True)

    # 1. same line count & order
    assert len(original_lines) == len(output_lines) == summary["line_count"]

    # 2. line endings identical per line
    for i, (a, b) in enumerate(zip(original_lines, output_lines)):
        ea = a[len(a.rstrip("\r\n")):]
        eb = b[len(b.rstrip("\r\n")):]
        assert ea == eb, f"newline changed at line {i+1}"

    # 3. final newline state preserved (source has none)
    assert not output_lines[-1].endswith(("\n", "\r"))

    # 4. untranslated/empty lines byte-identical
    assert output_lines[1] == "\n"
    assert output_lines[6] == "\n"
    assert output_lines[9] == "پایان بازی"  # line 10 was translated

    # 5. placeholders intact
    text = out.read_text(encoding="utf-8")
    assert "{PLAYER_NAME}" in text
    assert "{PLAYER_HP}" in text
    assert "%d" in text

    # 6. summary sanity
    assert summary["changed_lines"] == 8
    assert summary["size"] > 0
    assert os.path.exists(summary["path"])


def test_export_crlf_file_keeps_crlf(exporter, tmp_path):
    content = "Hello\r\nWorld\r\n"
    manager = build_pipeline(content)
    out = tmp_path / "crlf.txt"
    exporter.export_file(str(out), content, manager.entries, "utf-8")
    data = out.read_bytes()
    assert b"\r\n" in data
    assert data.replace(b"\r\n", b"\n").count(b"\n") == 2
    assert data.endswith(b"\r\n") or b"\r\n" in data.split(b"\n")[0]


def test_export_utf8_bom_restored(exporter, tmp_path):
    content = "Hello\n"
    manager = build_pipeline(content)
    out = tmp_path / "bom.txt"
    exporter.export_file(str(out), content, manager.entries, "utf-8-sig")
    assert out.read_bytes().startswith(b"\xef\xbb\xbf")


def test_export_source_file_never_overwritten(exporter, tmp_path):
    source = tmp_path / "source.txt"
    source.write_text(GAME_FILE_CONTENT, encoding="utf-8")
    manager = build_pipeline(GAME_FILE_CONTENT)
    with pytest.raises(ExportError):
        exporter.export_file(
            str(source), GAME_FILE_CONTENT, manager.entries, "utf-8",
            source_path=str(source),
        )
    # source untouched
    assert source.read_text(encoding="utf-8") == GAME_FILE_CONTENT


def test_export_partial_translation_only_changes_translated(exporter, tmp_path):
    manager = build_pipeline(GAME_FILE_CONTENT)
    # revert a few lines to pending (id 1 = line 1, id 4 = line 5)
    manager.reset_translation(1)
    manager.reset_translation(4)
    out = tmp_path / "partial.txt"
    summary = exporter.export_file(str(out), GAME_FILE_CONTENT, manager.entries, "utf-8")
    text = out.read_text(encoding="utf-8")
    assert "WELCOME TO THE GAME" in text          # untouched original line
    assert "Player health: {PLAYER_HP}" in text   # untouched original line
    assert "به بازی خوش آمدید" not in text
    assert summary["changed_lines"] == 6


def test_export_unencodable_raises_and_writes_nothing(exporter, tmp_path):
    content = "سلام\n"
    analysis = TextAnalyzer().analyze(content)
    manager = TranslationManager()
    manager.load_entries(analysis["entries"])
    manager.update_translation(1, "ترجمه فارسی")
    out = tmp_path / "impossible.txt"
    with pytest.raises(ExportError):
        exporter.export_file(str(out), content, manager.entries, "cp1252")
    assert not out.exists()  # nothing partial on disk


def test_pre_save_check(exporter):
    manager = build_pipeline(GAME_FILE_CONTENT)
    ok = exporter.pre_save_check(GAME_FILE_CONTENT, manager.entries, "utf-8")
    assert ok["ok"] is True
    bad = exporter.pre_save_check(GAME_FILE_CONTENT, manager.entries, "cp1252")
    assert bad["ok"] is False


def test_nothing_translated_blocked_at_app_layer():
    # app layer blocks exports with 0 translations (checked in bridge tests)
    analysis = TextAnalyzer().analyze("Hello\n")
    manager = TranslationManager()
    manager.load_entries(analysis["entries"])
    assert manager.get_translated_entries() == []
