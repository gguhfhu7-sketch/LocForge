"""Unit tests: line analysis (تحلیل خطوط، تورفتگی، تکراری‌ها، Placeholderها)."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.translation.text_analyzer import TextAnalyzer


@pytest.fixture
def analyzer():
    return TextAnalyzer()


def test_basic_analysis(analyzer):
    result = analyzer.analyze("Hello\nWorld\n")
    assert result["total_lines"] == 2
    assert result["translatable_count"] == 2
    assert result["entries"][0].line_number == 1
    assert result["entries"][1].line_number == 2


def test_empty_lines_preserved_but_not_translatable(analyzer):
    content = "First line\n\nThird line\n"
    result = analyzer.analyze(content)
    assert result["total_lines"] == 3
    assert result["translatable_count"] == 2
    assert result["empty_lines"] == 1
    # line numbers of the original file are kept
    assert [e.line_number for e in result["entries"]] == [1, 3]


def test_indent_and_trailing_captured(analyzer):
    result = analyzer.analyze("    Indented text   \n")
    entry = result["entries"][0]
    assert entry.indent == "    "
    assert entry.trailing == "   "
    assert entry.original == "Indented text"


def test_line_endings_captured(analyzer):
    result = analyzer.analyze("one\r\ntwo\nthree", ["CRLF", "LF", "NONE"])
    assert result["entries"][0].newline == "CRLF"
    assert result["entries"][1].newline == "LF"
    assert result["entries"][2].newline == "NONE"


def test_placeholders_detected_per_line(analyzer):
    result = analyzer.analyze(
        "Hello {PLAYER_NAME}\nHP: {PLAYER_HP}\nCoins: %d\nPercent: 100%%\nFormat: %03d\n"
    )
    placeholders = [e.placeholders for e in result["entries"]]
    assert placeholders[0] == ["{PLAYER_NAME}"]
    assert placeholders[1] == ["{PLAYER_HP}"]
    assert placeholders[2] == ["%d"]
    assert placeholders[3] == ["%%"]
    assert placeholders[4] == ["%03d"]


def test_duplicate_detection(analyzer):
    content = "Same line\nDifferent line\nSame line\n"
    result = analyzer.analyze(content)
    entries = result["entries"]
    assert entries[0].is_duplicate is False
    assert entries[1].is_duplicate is False
    assert entries[2].is_duplicate is True
    assert entries[2].duplicate_of == 1  # line number of first occurrence


def test_symbol_only_lines_skipped(analyzer):
    result = analyzer.analyze("-------\nReal text\n====\n")
    assert result["translatable_count"] == 1


def test_whitespece_only_lines_skipped(analyzer):
    result = analyzer.analyze("   \n\t\nReal\n")
    assert result["translatable_count"] == 1
    assert result["empty_lines"] == 2


def test_id_sequential_and_unique(analyzer):
    result = analyzer.analyze("A\n\nB\nC\n")
    ids = [e.id for e in result["entries"]]
    assert ids == [1, 2, 3]


def test_none_content_raises(analyzer):
    from core.utils.exceptions import AnalysisError

    with pytest.raises(AnalysisError):
        analyzer.analyze(None)


def test_segments_dict_view(analyzer):
    result = analyzer.analyze("Hello\n")
    assert isinstance(result["segments"], list)
    assert result["segments"][0]["original"] == "Hello"
    assert result["segments"][0]["status"] == "pending"
