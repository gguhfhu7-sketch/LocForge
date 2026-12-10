"""Unit tests: placeholder protection (شناسایی، محافظت و بازیابی Placeholder)."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.translation.placeholder_protector import PlaceholderProtector
from core.formats.protection.placeholder_detector import PlaceholderDetector


@pytest.fixture
def protector():
    return PlaceholderProtector()


@pytest.fixture
def detector():
    return PlaceholderDetector()


class TestDetection:
    def test_curly_variables(self, detector):
        assert detector.detect("Player: {PLAYER_NAME}") == ["{PLAYER_NAME}"]
        assert detector.detect("{hp} and {item_03}") == ["{hp}", "{item_03}"]
        assert detector.detect("{0}") == ["{0}"]

    def test_printf_family(self, detector):
        assert detector.detect("%s") == ["%s"]
        assert detector.detect("%d") == ["%d"]
        assert detector.detect("%03d") == ["%03d"]
        assert detector.detect("%1$s") == ["%1$s"]
        assert detector.detect("%-5.2f") == ["%-5.2f"]

    def test_percent_escape(self, detector):
        assert detector.detect("100%% sure") == ["%%"]

    def test_double_curly(self, detector):
        assert detector.detect("{{player_name}}") == ["{{player_name}}"]

    def test_dollar_curly(self, detector):
        assert detector.detect("${gold}") == ["${gold}"]

    def test_angle_tags(self, detector):
        assert detector.detect("<b>bold</b>") == ["<b>", "</b>"]
        assert detector.detect("<color=#ff0000>text</color>") == ["<color=#ff0000>", "</color>"]

    def test_mixed(self, detector):
        found = detector.detect("{NAME} has %d coins, 100%%!")
        assert found == ["{NAME}", "%d", "%%"]

    def test_no_false_positive_on_math(self, detector):
        # 2+2 and plain text contain no placeholders
        assert detector.detect("2 + 2 = 4") == []
        assert detector.detect("Hello world") == []

    def test_empty(self, detector):
        assert detector.detect("") == []


class TestProtectRestore:
    def test_protect_replaces_with_tokens(self, protector):
        result = protector.protect("Player: {PLAYER_NAME} has %d HP")
        assert result["protected_text"] == "Player: __LF_PH_0__ has __LF_PH_1__ HP"
        assert result["placeholders"] == ["{PLAYER_NAME}", "%d"]
        assert result["tokens"] == ["__LF_PH_0__", "__LF_PH_1__"]

    def test_repeated_placeholder(self, protector):
        result = protector.protect("%s vs %s")
        assert result["placeholders"] == ["%s", "%s"]
        assert result["protected_text"] == "__LF_PH_0__ vs __LF_PH_1__"

    def test_restore_returns_placeholders(self, protector):
        result = protector.protect("Hello {NAME}")
        restored = protector.restore("سلام __LF_PH_0__", result["placeholders"])
        assert restored == "سلام {NAME}"

    def test_restore_missing_token_raises(self, protector):
        result = protector.protect("Hello {NAME}")
        with pytest.raises(ValueError):
            protector.restore("سلام (توکن حذف شد)", result["placeholders"])

    def test_full_cycle_preserves_all_required_samples(self, protector):
        samples = [
            "Player name: {PLAYER_NAME}",
            "Player health: {PLAYER_HP}",
            "You have collected %d coins.",
            "Score: %s / %s",
            "Progress: 50%%",
            "Bonus: %03d points",
            "Positional: %1$s then %2$s",
            "{gold} + {silver} + {bronze}",
        ]
        for text in samples:
            result = protector.protect(text)
            fake_translation = "ترجمه‌شده: " + result["protected_text"]
            restored = protector.restore(fake_translation, result["placeholders"])
            for placeholder in result["placeholders"]:
                assert placeholder in restored, f"{placeholder} lost from {text}"

    def test_validate_protected_detects_loss(self, protector):
        result = protector.protect("HP: {HP}")
        check = protector.validate_protected(
            result["protected_text"], "سلامتی بدون توکن", result["placeholders"]
        )
        assert check["valid"] is False
        assert check["missing"] == ["__LF_PH_0__"]

    def test_validate_restored_detects_extra(self, protector):
        check = protector.validate_restored("Hello world", "سلام {FAKE} دنیا")
        assert check["valid"] is False

    def test_validate_restored_ok(self, protector):
        check = protector.validate_restored(
            "Hello {NAME} %d", "سلام {NAME} %d"
        )
        assert check["valid"] is True


class TestLegacyCompatibility:
    def test_legacy_token_restore(self, protector):
        restored = protector.restore_legacy(
            "سلام __LF_PLACEHOLDER_0__", ["{NAME}"]
        )
        assert restored == "سلام {NAME}"
