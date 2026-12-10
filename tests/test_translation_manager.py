"""Unit tests: translation manager state (ذخیره ترجمه، وضعیت‌ها، جست‌وجو)."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.translation.text_analyzer import TextAnalyzer
from core.translation.translation_manager import TranslationManager
from core.utils.exceptions import TranslationError, ValidationError


@pytest.fixture
def manager():
    manager = TranslationManager()
    analysis = TextAnalyzer().analyze(
        "Welcome, {PLAYER}!\n\nPress START.\nPress START.\n"
    )
    manager.load_entries(analysis["entries"])
    return manager


def test_load_entries_protects_placeholders(manager):
    entry = manager.entries[0]
    assert entry["placeholders"] == ["{PLAYER}"]
    assert entry["protected_text"] == "Welcome, __LF_PH_0__!"


def test_update_translation_saves_and_status(manager):
    manager.update_translation(1, "خوش آمدی __LF_PH_0__!")
    entry = manager.entries_by_id[1]
    assert entry["status"] == "translated"
    assert entry["translated"] == "خوش آمدی {PLAYER}!"


def test_update_translation_rejects_lost_placeholder(manager):
    with pytest.raises(ValidationError):
        manager.update_translation(1, "خوش آمدی (بدون توکن)")


def test_update_translation_restores_original_placeholder(manager):
    manager.update_translation(1, "خوش آمدی __LF_PH_0__!")
    assert manager.entries_by_id[1]["translated"].endswith("{PLAYER}!")


def test_update_unknown_segment_raises(manager):
    with pytest.raises(TranslationError):
        manager.update_translation(999, "هرچیزی")


def test_statistics_flow(manager):
    stats = manager.get_statistics()
    assert stats["total"] == 3  # 4 lines, one empty
    assert stats["translated"] == 0
    assert stats["pending"] == 3
    assert stats["percent"] == 0.0

    manager.update_translation(1, "خوش آمدی __LF_PH_0__!")
    manager.update_translation(2, "دکمه استارت را فشار بده.")
    stats = manager.get_statistics()
    assert stats["translated"] == 2
    assert stats["pending"] == 1
    assert stats["percent"] == 66.7


def test_reset_translation(manager):
    manager.update_translation(1, "خوش آمدی __LF_PH_0__!")
    manager.reset_translation(1)
    entry = manager.entries_by_id[1]
    assert entry["status"] == "pending"
    assert entry["translated"] == ""


def test_apply_ai_result_success(manager):
    ok = manager.apply_ai_result(1, "خوش آمدی {PLAYER}!")
    assert ok is True
    assert manager.entries_by_id[1]["status"] == "translated"


def test_apply_ai_result_failure_marks_failed(manager):
    ok = manager.apply_ai_result(1, None, error="خطای API")
    assert ok is False
    entry = manager.entries_by_id[1]
    assert entry["status"] == "failed"
    assert entry["error"] == "خطای API"


def test_apply_duplicate_reuses_translation(manager):
    manager.update_translation(2, "دکمه استارت را فشار بده.")
    # entry 3 duplicates line 3 == entry 2's text (line numbers 2 and 3)
    entry3 = manager.entries[2]
    assert entry3["is_duplicate"] is True
    ok = manager.apply_duplicate_source(entry3["id"])
    assert ok is True
    assert manager.entries_by_id[entry3["id"]]["translated"] == "دکمه استارت را فشار بده."


def test_search_in_original_and_translation(manager):
    manager.update_translation(2, "دکمه استارت را فشار بده.")
    assert len(manager.search("START", scope="original")) == 2
    assert len(manager.search("استارت", scope="translated")) == 1
    assert len(manager.search("START", scope="translated")) == 0
    assert len(manager.search("start", scope="both")) == 2  # case-insensitive


def test_filter_by_status(manager):
    manager.update_translation(1, "خوش آمدی __LF_PH_0__!")
    pending = manager.filter_entries(status="pending")
    translated = manager.filter_entries(status="translated")
    failed = manager.filter_entries(status="failed")
    assert len(pending) == 2
    assert len(translated) == 1
    assert len(failed) == 0


def test_get_entries_by_status(manager):
    manager.update_translation(1, "خوش آمدی __LF_PH_0__!")
    manager.apply_ai_result(2, None, error="bad")
    assert len(manager.get_translated_entries()) == 1
    assert len(manager.get_pending_entries()) == 1
    assert len(manager.get_failed_entries()) == 1


def test_segments_dict_view(manager):
    segments = manager.segments
    assert isinstance(segments[0], dict)
    assert "protected_text" in segments[0]


def test_reset_failed_to_pending(manager):
    manager.apply_ai_result(1, None, error="خطای قدیمی")
    manager.apply_ai_result(2, "ترجمه", None)
    assert manager.get_failed_entries() and manager.get_pending_entries()

    count = manager.reset_failed_to_pending()
    assert count == 1
    assert len(manager.get_failed_entries()) == 0
    entry = manager.entries_by_id[1]
    assert entry["status"] == "pending"
    assert entry["error"] == ""
    # translated entry untouched
    assert manager.entries_by_id[2]["status"] == "translated"


def test_reset_failed_to_pending_respects_ids(manager):
    manager.apply_ai_result(1, None, error="a")
    manager.apply_ai_result(3, None, error="b")
    count = manager.reset_failed_to_pending([1])
    assert count == 1
    assert manager.entries_by_id[1]["status"] == "pending"
    assert manager.entries_by_id[3]["status"] == "failed"
