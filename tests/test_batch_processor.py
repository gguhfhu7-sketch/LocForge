"""Unit tests: batch processor end-to-end with a fake provider + API error handling."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.batch.batch_processor import BatchProcessor
from core.batch.retry_manager import RetryManager
from core.utils.exceptions import ProviderError, ProviderNotConfiguredError


def _segments(count):
    return [
        {
            "id": i + 1,
            "line_number": i + 1,
            "original": f"Line {i + 1}",
            "protected_text": f"Line {i + 1}",
            "placeholders": [],
            "status": "pending",
        }
        for i in range(count)
    ]


class FakeProvider:
    """Scriptable fake translate_fn source."""

    def __init__(self, responses=None, errors=None):
        self.responses = list(responses or [])
        self.errors = list(errors or [])
        self.calls = []

    def translate_fn(self, texts):
        self.calls.append(texts)
        if self.errors:
            raise self.errors.pop(0)
        if self.responses:
            response = self.responses.pop(0)
            if isinstance(response, Exception):
                raise response
            return response
        return "\n".join(f"[{i}] ترجمه {t}" for i, t in enumerate(texts, start=1))


def test_all_segments_translated():
    processor = BatchProcessor(batch_size=3)
    segments = _segments(7)
    results = {}

    summary = processor.run(
        segments,
        translate_fn=lambda texts: "\n".join(
            f"[{i}] ترجمهٔ {t}" for i, t in enumerate(texts, start=1)
        ),
        on_result=lambda sid, text, error: results.__setitem__(sid, (text, error)),
        on_progress=lambda done, total: None,
        on_log=lambda level, msg: None,
    )

    assert summary["succeeded"] == 7
    assert summary["failed"] == 0
    assert summary["cancelled"] is False
    assert all(text and not error for text, error in results.values())
    assert results[7][0] == "ترجمهٔ Line 7"


def test_one_bad_line_does_not_kill_batch():
    # batch of 2 where index [2] is never answered, and the single-item
    # retry also fails (no numbered line at all)
    processor = BatchProcessor(batch_size=2, max_item_retry_rounds=1)
    segments = _segments(2)
    results = {}
    attempts = {"n": 0}

    def translate_fn(texts):
        attempts["n"] += 1
        if len(texts) > 1:
            return "[1] پاسخ درست\nbroken line without number"
        return "بدون هیچ شماره‌ای"

    summary = processor.run(
        segments, translate_fn=translate_fn,
        on_result=lambda sid, t, e: results.__setitem__(sid, (t, e)),
        on_log=lambda level, msg: None,
    )
    assert attempts["n"] == 2  # batch call + single retry
    assert results[1][0] == "پاسخ درست"
    assert results[2][1]  # segment 2 has an error
    assert summary["succeeded"] == 1
    assert summary["failed"] == 1


def test_placeholder_loss_is_retried_then_recovered():
    """First response drops the token; single-item retry returns it properly."""
    processor = BatchProcessor(batch_size=1, max_item_retry_rounds=2)
    segments = [
        {"id": 1, "line_number": 1, "original": "HP: {HP}",
         "protected_text": "HP: __LF_PH_0__", "placeholders": ["{HP}"],
         "status": "pending"}
    ]
    results = {}
    attempts = {"n": 0}

    def translate_fn(texts):
        attempts["n"] += 1
        if attempts["n"] == 1:
            return "[1] سلامتی (توکن حذف شد!)"
        return "[1] سلامتی: __LF_PH_0__"

    summary = processor.run(
        segments, translate_fn=translate_fn,
        on_result=lambda sid, t, e: results.__setitem__(sid, (t, e)),
        on_log=lambda level, msg: None,
    )
    assert attempts["n"] == 2
    assert results[1][0] == "سلامتی: {HP}"
    assert summary["succeeded"] == 1


def test_placeholder_loss_permanent_marks_failed():
    processor = BatchProcessor(batch_size=1, max_item_retry_rounds=1)
    segments = [
        {"id": 1, "line_number": 1, "original": "HP: {HP}",
         "protected_text": "HP: __LF_PH_0__", "placeholders": ["{HP}"],
         "status": "pending"}
    ]
    results = {}

    def translate_fn(_texts):
        return "[1] بدون توکن"

    summary = processor.run(
        segments, translate_fn=translate_fn,
        on_result=lambda sid, t, e: results.__setitem__(sid, (t, e)),
        on_log=lambda level, msg: None,
    )
    assert summary["failed"] == 1
    assert results[1][1]


def test_cancel_stops_processing():
    processor = BatchProcessor(batch_size=1)
    segments = _segments(5)
    calls = {"n": 0}

    def translate_fn(texts):
        calls["n"] += 1
        return f"[1] ت{calls['n']}"

    def cancel_check():
        return calls["n"] >= 2

    summary = processor.run(
        segments, translate_fn=translate_fn,
        on_result=lambda sid, t, e: None,
        on_log=lambda level, msg: None,
        cancel_check=cancel_check,
    )
    assert summary["cancelled"] is True
    assert calls["n"] == 2
    assert summary["succeeded"] == 2


def test_api_error_marks_batch_failed_and_continues():
    processor = BatchProcessor(batch_size=2)
    segments = _segments(4)
    results = {}

    def translate_fn(texts):
        if texts[0].startswith("Line 3"):
            raise ProviderError("خطای سرور 500")
        return "\n".join(f"[{i}] ت" for i, _ in enumerate(texts, start=1))

    summary = processor.run(
        segments, translate_fn=translate_fn,
        on_result=lambda sid, t, e: results.__setitem__(sid, e or "ok"),
        on_log=lambda level, msg: None,
    )
    assert results[1] == "ok"
    assert results[2] == "ok"
    assert "500" in results[3]
    assert "500" in results[4]
    assert summary["succeeded"] == 2
    assert summary["failed"] == 2


def test_transient_error_retried_with_backoff(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    manager = RetryManager(max_retries=2, backoff_base=1.0)
    attempts = {"n": 0}

    def flaky():
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise ProviderError("429 rate limit exceeded")
        return "OK"

    assert manager.call_with_retries(flaky) == "OK"
    assert attempts["n"] == 3


def test_non_transient_error_not_retried():
    manager = RetryManager(max_retries=3)
    attempts = {"n": 0}

    def broken():
        attempts["n"] += 1
        raise ProviderNotConfiguredError("کلید API ثبت نشده است")

    with pytest.raises(ProviderNotConfiguredError):
        manager.call_with_retries(broken)
    assert attempts["n"] == 1


def test_retries_exhausted_raises_last_error(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    manager = RetryManager(max_retries=1)
    attempts = {"n": 0}

    def always_fails():
        attempts["n"] += 1
        raise ProviderError("503 service unavailable")

    with pytest.raises(ProviderError):
        manager.call_with_retries(always_fails)
    assert attempts["n"] == 2  # initial + 1 retry


def test_cancel_between_retries():
    manager = RetryManager(max_retries=2)

    def flaky():
        raise ProviderError("timeout")

    with pytest.raises(Exception):
        manager.call_with_retries(flaky, cancel_check=lambda: True)


def test_progress_callback_fired_per_batch():
    processor = BatchProcessor(batch_size=3)
    segments = _segments(7)
    progress_calls = []

    processor.run(
        segments,
        translate_fn=lambda texts: "\n".join(
            f"[{i}] ت" for i, _ in enumerate(texts, start=1)
        ),
        on_progress=lambda done, total: progress_calls.append((done, total)),
        on_log=lambda level, msg: None,
    )
    assert progress_calls[-1] == (7, 7)
    assert len(progress_calls) >= 3  # at least one per batch


# ---------------------------------------------------------------- progress
# Regression tests for the "progress bar reports errors / freezes although
# the file is fully translated" bug family.


def test_recovered_items_counted_in_progress():
    """Items rescued by the item-level retry MUST advance `done` too.

    Before the fix the final progress stayed at (1, 2) although both lines
    were translated — the bar froze below 100% and looked "stopped".
    """
    processor = BatchProcessor(batch_size=2, max_item_retry_rounds=2)
    segments = _segments(2)
    progress = []
    results = {}
    attempts = {"n": 0}

    def translate_fn(texts):
        attempts["n"] += 1
        if len(texts) > 1:
            # index [2] missing from the answer -> item retry
            return "[1] ترجمه یک\nbroken line without number"
        return "[1] ترجمه دو"

    summary = processor.run(
        segments, translate_fn=translate_fn,
        on_result=lambda sid, t, e: results.__setitem__(sid, (t, e)),
        on_progress=lambda done, total: progress.append((done, total)),
        on_log=lambda level, msg: None,
    )

    assert summary["succeeded"] == 2
    assert summary["failed"] == 0
    assert results[1][0] == "ترجمه یک"
    assert results[2][0] == "ترجمه دو"
    assert progress[-1] == (2, 2)


def test_cancel_during_api_call_is_not_an_error():
    """Cancelling mid-batch must return a cancelled summary, NOT mark the
    batch lines as failed (that error then leaked into the UI and even into
    the NEXT run's result display)."""
    from core.utils.exceptions import ProviderCancelledError

    processor = BatchProcessor(batch_size=2)
    segments = _segments(4)
    results = {}

    def translate_fn(texts):
        if texts[0].startswith("Line 3"):
            raise ProviderCancelledError("عملیات توسط کاربر لغو شد.", "Cancelled by user.")
        return "\n".join(f"[{i}] ت" for i, _ in enumerate(texts, start=1))

    summary = processor.run(
        segments, translate_fn=translate_fn,
        on_result=lambda sid, t, e: results.__setitem__(sid, (t, e)),
        on_log=lambda level, msg: None,
    )

    assert summary["cancelled"] is True
    assert summary["failed"] == 0
    assert summary["succeeded"] == 2
    assert 3 not in results and 4 not in results  # never marked failed


def test_cancel_during_item_retry_leaves_items_pending():
    """Cancel while single-item retries run: recovered items apply, the rest
    stay untouched (pending) — no fake failures."""
    processor = BatchProcessor(batch_size=1, max_item_retry_rounds=1)
    segments = _segments(2)
    results = {}
    calls = {"n": 0}

    def translate_fn(texts):
        calls["n"] += 1
        return "بدون هیچ شماره‌ای"  # always unparseable

    def cancel_check():
        return calls["n"] >= 1  # cancelled from the first item retry onward

    summary = processor.run(
        segments, translate_fn=translate_fn,
        on_result=lambda sid, t, e: results.__setitem__(sid, (t, e)),
        on_log=lambda level, msg: None,
        cancel_check=cancel_check,
    )

    assert summary["cancelled"] is True
    assert summary["failed"] == 0
    assert results == {}  # no error marks leaked to the manager
