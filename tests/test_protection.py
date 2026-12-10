"""Placeholder protection tests — detect → protect → translate → restore.

These guards are what make game placeholders ({NAME}, %s, <color=#fff>, ...)
survive AI translation untouched. A regression here corrupts game files.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.formats.protection.placeholder_detector import PlaceholderDetector
from core.formats.protection.placeholder_registry import PlaceholderRegistry
from core.formats.protection.placeholder_validator import PlaceholderValidator
from core.formats.protection import protection_rules


class TestDetector:
    def test_curly_variables(self):
        found = PlaceholderDetector().detect("Hello {PLAYER_NAME}, hp={hp_2}")
        assert found == ["{PLAYER_NAME}", "{hp_2}"]

    def test_printf_family_and_escape(self):
        found = PlaceholderDetector().detect("Got %d of %s (100%%)")
        assert "%d" in found and "%s" in found and "%%" in found

    def test_angle_tags(self):
        found = PlaceholderDetector().detect("<color=#ff0000>red</color> <b>x</b>")
        assert "<color=#ff0000>" in found and "</color>" in found and "<b>" in found

    def test_double_curly_not_double_matched(self):
        found = protection_rules.find_placeholders("Hi {{name}}")
        assert found.count("{{name}}") == 1
        assert "{name}" not in found

    def test_dollar_curly(self):
        assert "${user_id}" in protection_rules.find_placeholders("id=${user_id}")

    def test_empty_text(self):
        assert PlaceholderDetector().detect("") == []


class TestRegistry:
    def test_protect_restore_roundtrip(self):
        reg = PlaceholderRegistry()
        original = "Hello {NAME}, you have %d coins"
        protected = reg.protect(original)

        assert protected["placeholders"] == ["{NAME}", "%d"]
        assert protected["tokens"] == ["__LF_PH_0__", "__LF_PH_1__"]
        assert "{NAME}" not in protected["protected_text"]

        restored = reg.restore("سلام __LF_PH_0__، __LF_PH_1__ سکه", protected["placeholders"])
        assert restored == "سلام {NAME}، %d سکه"

    def test_repeated_placeholder_all_occurrences_survive(self):
        reg = PlaceholderRegistry()
        original = "{N} + {N} = twice {N}"
        protected = reg.protect(original)
        # designed contract (same as test_placeholder_protector.py): repeated
        # placeholders get one token per occurrence; restore maps them all back
        assert protected["placeholders"] == ["{N}", "{N}", "{N}"]
        restored = reg.restore(protected["protected_text"], protected["placeholders"])
        assert restored == original
        assert restored.count("{N}") == 3

    def test_restore_missing_token_raises(self):
        reg = PlaceholderRegistry()
        with pytest.raises(ValueError):
            reg.restore("ترجمه بدون توکن", ["{NAME}"])

    def test_find_tokens(self):
        reg = PlaceholderRegistry()
        assert reg.find_tokens("a __LF_PH_0__ b __LF_PH_2__") == [0, 2]


class TestValidator:
    def test_validate_tokens_ok(self):
        v = PlaceholderValidator()
        result = v.validate_tokens("x {A} y", "توکن __LF_PH_0__ مانده", ["{A}"])
        assert result["valid"] is True and result["missing"] == []

    def test_validate_tokens_missing(self):
        v = PlaceholderValidator()
        result = v.validate_tokens("x {A} {B} y", "فقط __LF_PH_0__", ["{A}", "{B}"])
        assert result["valid"] is False
        assert "__LF_PH_1__" in result["missing"]

    def test_validate_tokens_extra(self):
        v = PlaceholderValidator()
        result = v.validate_tokens("x", "متنی با __LF_PH_7__ ساختگی", [])
        assert result["valid"] is False
        assert any("7" in e for e in result["extra"])

    def test_validate_restored_multiset(self):
        v = PlaceholderValidator()
        ok = v.validate_restored("hp {hp} and {mp}", "جان {hp} و {mp}")
        assert ok["valid"] is True

    def test_validate_restored_detects_lost_placeholder(self):
        v = PlaceholderValidator()
        ok = v.validate_restored("hp {hp} and {mp}", "جان {hp} فقط")
        assert ok["valid"] is False

    def test_validate_restored_detects_invented_placeholder(self):
        v = PlaceholderValidator()
        ok = v.validate_restored("plain text", "متن {junk}")
        assert ok["valid"] is False
