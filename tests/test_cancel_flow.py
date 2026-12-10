"""Cancel-flow test — the «لغو» bug reported on v1, now verified for real.

Starts a REAL batch translation against a slow fake server (2s per request),
cancels mid-run through the bridge (the same slot the UI button calls), and
verifies:
  1. the run actually stops (no stuck «در حال ترجمه»),
  2. batches completed before the cancel ARE persisted on disk,
  3. the run state is clean afterwards so a new run can start,
  4. retry afterwards translates the remaining lines.

LF-BUG-005: this module used to run the whole scenario AT IMPORT TIME and
called ``os._exit`` — that made ``python -m pytest tests`` hard-exit during
collection with no output. The scenario now lives inside a pytest test
function (with plain asserts) and can still be run standalone:
``python tests/test_cancel_flow.py``.
"""

import json
import os
import sys
import tempfile
import time
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

os.environ.setdefault("NO_PROXY", "127.0.0.1,localhost")
os.environ.setdefault("no_proxy", "127.0.0.1,localhost")

_SERVER_PORT = 8811
_stack = None  # (QApplication, bridge, server) built once per process


def _build_stack():
    """Build the QApplication + bridge + fake server (lazily, once)."""
    global _stack
    if _stack is not None:
        return _stack

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--no-sandbox --disable-gpu")
    os.environ["LOCFORGE_DATA_DIR"] = tempfile.mkdtemp(prefix="lf_cancel_")

    from fake_openai_server import Handler, serve

    server = serve(_SERVER_PORT)
    Handler.delay_seconds = 2.0  # each batch request takes 2s

    # A QCoreApplication is enough for this scenario: every slot used here
    # (start/cancel/get_ai_run_state/ws_save) is pure logic + signals, no
    # native dialogs. It also keeps the test runnable on headless CI boxes
    # where QtWidgets (libEGL) is unavailable.
    from PySide6.QtCore import QCoreApplication

    app = QCoreApplication.instance() or QCoreApplication(sys.argv)
    from bridge.ui_bridge import LocForgeBridge

    bridge = LocForgeBridge()
    _stack = (app, bridge, server)
    return _stack


def _pump(app, ms):
    end = time.time() + ms / 1000
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def _run_scenario():
    app, bridge, _server = _build_stack()
    core = bridge.app

    core.ws_create_project("Cancel Test")
    fx = Path(os.environ["LOCFORGE_DATA_DIR"]) / "fx"
    fx.mkdir(parents=True, exist_ok=True)
    (fx / "big.txt").write_text(
        "\n".join(f"Line number {i} of the game text" for i in range(1, 9)),
        encoding="utf-8",
    )
    core.ws_add_files([str(fx / "big.txt")])
    core.update_ai_settings({
        "base_url": f"http://127.0.0.1:{_SERVER_PORT}/v1",
        "model": "fake-model-small",
        "batch_size": 2,
        "timeout": 30,
        "max_retries": 0,
    })
    core.save_api_key("openai", "k-test")

    print("== شروع ترجمه روی سرور کند (هر درخواست ۲ ثانیه) ==")
    res = json.loads(bridge.start_ai_translation())
    assert res.get("success") and res.get("started"), str(res)[:160]

    _pump(app, 4500)  # بچ اول تمام می‌شود، بچ دوم در حال اجرا
    state = json.loads(bridge.get_ai_run_state())
    assert state.get("running") is True, "run should still be in flight"

    print("== لغو از طریق همان اسلات دکمه لغو ==")
    cancel_res = json.loads(bridge.cancel_ai_translation())
    assert cancel_res.get("success") and cancel_res.get("cancelling"), str(cancel_res)[:160]

    deadline = time.time() + 30
    while time.time() < deadline:
        _pump(app, 100)
        state = json.loads(bridge.get_ai_run_state())
        if not state.get("running"):
            break
    assert not state.get("running"), "run must stop after cancel (no stuck state)"

    summary = state.get("finished_summary") or {}
    assert summary.get("cancelled") is True, str(summary)[:200]
    assert summary.get("succeeded", 0) >= 1, str(summary)[:200]
    # LF-BUG-014: completed_batches must reflect reality, not the total.
    if "completed_batches" in summary:
        assert summary["completed_batches"] < summary.get("total_batches", 99), (
            f"cancelled run reported all batches completed: {summary}"
        )

    # پایداری: بچ‌های انجام‌شده قبل از لغو باید روی دیسک باشند
    saved = core.ws_save()
    files_stats = {f["name"]: f["stats"]["translated"] for f in core.ws_doc["files"]}
    assert files_stats.get("big.txt", 0) >= summary.get("succeeded", 0), str(files_stats)

    # بعد از لغو، اجرای جدید باید ممکن باشد (وضعیت قفل نشده)
    from fake_openai_server import Handler

    Handler.delay_seconds = 0.0
    res2 = json.loads(bridge.start_ai_translation())
    assert res2.get("success"), str(res2)[:200]
    deadline = time.time() + 30
    while time.time() < deadline:
        _pump(app, 100)
        state = json.loads(bridge.get_ai_run_state())
        if not state.get("running"):
            break
    final = json.loads(bridge.ws_save())
    assert final["statistics"]["translated"] == 8, str(final["statistics"])


def test_cancel_flow():
    """Full cancel/retry scenario against a slow fake provider server."""
    _run_scenario()


if __name__ == "__main__":
    try:
        test_cancel_flow()
    except AssertionError as error:
        print(f"\n  ✘ {error}")
        raise SystemExit(1)
    print("\nنتیجه: همه بررسی‌های لغو موفق بود.")
