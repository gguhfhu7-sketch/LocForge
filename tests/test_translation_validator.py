"""Unit tests: translation validation (اعتبارسنجی ترجمه)."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.translation.translation_validator import TranslationValidator


@pytest.fixture
def validator():
    return TranslationValidator()


def _segment(original="Hello world", placeholders=None):
    return {
        "id": 1,
        "line_number": 1,
        "original": original,
        "placeholders": placeholders or [],
    }


def test_valid_translation(validator):
    result = validator.validate(_segment(), "سلام دنیا")
    assert result["valid"] is True
    assert result["errors"] == []


def test_empty_translation_rejected(validator):
    result = validator.validate(_segment(), "   ")
    assert result["valid"] is False
    assert any("خالی" in e for e in result["errors"])


def test_non_string_rejected(validator):
    result = validator.validate(_segment(), 12345)
    assert result["valid"] is False


def test_missing_placeholder_token_rejected(validator):
    segment = _segment("HP: {HP}", placeholders=["{HP}"])
    result = validator.validate(segment, "سلامتی")  # token __LF_PH_0__ absent
    assert result["valid"] is False
    assert any("__LF_PH_0__" in e for e in result["errors"])


def test_placeholder_token_present_ok(validator):
    segment = _segment("HP: {HP}", placeholders=["{HP}"])
    result = validator.validate(segment, "سلامتی: __LF_PH_0__")
    assert result["valid"] is True


def test_newline_in_translation_rejected(validator):
    result = validator.validate(_segment(), "خط اول\nخط دوم")
    assert result["valid"] is False


def test_identical_english_translation_warns(validator):
    result = validator.validate(_segment("Press START"), "Press START")
    assert result["valid"] is True  # warning, not error
    assert len(result["warnings"]) == 1


def test_batch_missing_translation_reported(validator):
    segments = [_segment(), {"id": 2, "line_number": 2, "original": "B", "placeholders": []}]
    results = validator.validate_batch(segments, {1: "سلام"})
    assert results[0]["valid"] is True
    assert results[1]["valid"] is False
    assert results[1]["id"] == 2


def test_batch_all_valid(validator):
    segments = [_segment(), {"id": 2, "line_number": 2, "original": "B", "placeholders": []}]
    results = validator.validate_batch(segments, {1: "سلام", 2: "دو"})
    assert all(r["valid"] for r in results)
