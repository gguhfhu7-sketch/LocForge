"""Unit tests: response parsing/validation of model output."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.translation.response_validator import ResponseValidator


@pytest.fixture
def validator():
    return ResponseValidator()


def _segments(*texts):
    return [
        {"id": i + 1, "line_number": i + 1, "original": t,
         "placeholders": [], "protected_text": t}
        for i, t in enumerate(texts)
    ]


def test_parse_standard_numbered(validator):
    parsed = validator.parse_numbered_response(
        "[1] سلام\n[2] خداحافظ", 2
    )
    assert parsed["complete"] is True
    assert parsed["items"] == {1: "سلام", 2: "خداحافظ"}


def test_parse_with_extra_whitespace(validator):
    parsed = validator.parse_numbered_response(
        "  [1]   سلام دنیا  \n\n[2]  دو  ", 2
    )
    assert parsed["items"][1] == "سلام دنیا"


def test_parse_strips_code_fence(validator):
    parsed = validator.parse_numbered_response(
        "```\n[1] سلام\n[2] دو\n```", 2
    )
    assert parsed["complete"] is True


def test_missing_index_detected(validator):
    parsed = validator.parse_numbered_response("[1] سلام\n[3] سه", 3)
    assert parsed["complete"] is False
    assert any("[2]" in p for p in parsed["problems"])


def test_out_of_range_index_detected(validator):
    parsed = validator.parse_numbered_response("[1] سلام\n[9] اضافه", 2)
    assert any("نامعتبر" in p for p in parsed["problems"])


def test_empty_response(validator):
    parsed = validator.parse_numbered_response("", 2)
    assert parsed["complete"] is False
    assert parsed["problems"]


def test_unnumbered_response(validator):
    parsed = validator.parse_numbered_response("فقط یک متن بدون شماره", 1)
    assert parsed["complete"] is False
    assert any("شماره‌گذاری" in p for p in parsed["problems"])


def test_duplicate_index_keeps_longer(validator):
    parsed = validator.parse_numbered_response("[1] کوتاه\n[1] نسخه طولانی‌تر", 1)
    assert parsed["items"][1] == "نسخه طولانی‌تر"


def test_batch_response_happy_path(validator):
    segments = _segments("Hello", "World")
    result = validator.validate_batch_response(
        "[1] سلام\n[2] دنیا", segments, {1: "Hello", 2: "World"}
    )
    assert result["translations"] == {1: "سلام", 2: "دنیا"}
    assert result["failed"] == {}


def test_batch_response_with_placeholder_cycle(validator):
    segments = [
        {"id": 1, "line_number": 1, "original": "HP: {HP}",
         "placeholders": ["{HP}"], "protected_text": "HP: __LF_PH_0__"}
    ]
    result = validator.validate_batch_response(
        "[1] سلامتی: __LF_PH_0__", segments, {1: "HP: __LF_PH_0__"}
    )
    assert result["translations"] == {1: "سلامتی: {HP}"}


def test_batch_response_dropped_placeholder_fails_segment_only(validator):
    segments = [
        {"id": 1, "line_number": 1, "original": "HP: {HP}",
         "placeholders": ["{HP}"], "protected_text": "HP: __LF_PH_0__"},
        {"id": 2, "line_number": 2, "original": "World",
         "placeholders": [], "protected_text": "World"},
    ]
    result = validator.validate_batch_response(
        "[1] سلامتی بدون توکن\n[2] دنیا", segments, {1: "HP: __LF_PH_0__", 2: "World"}
    )
    # segment 1 fails, segment 2 succeeds — one bad line never kills the batch
    assert 2 in result["translations"]
    assert 1 in result["failed"]
    assert "Placeholder" in result["failed"][1] or "توکن" in result["failed"][1]


def test_batch_response_missing_line_fails_only_that_segment(validator):
    segments = _segments("One", "Two", "Three")
    result = validator.validate_batch_response(
        "[1] یک\n[3] سه", segments, {1: "One", 2: "Two", 3: "Three"}
    )
    assert 1 in result["translations"]
    assert 3 in result["translations"]
    assert 2 in result["failed"]
