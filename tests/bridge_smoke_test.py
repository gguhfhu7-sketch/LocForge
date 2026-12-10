"""Headless bridge integration test (no GUI required).

Instantiates the bridge (QObject only) and exercises every non-dialog slot,
simulating the JavaScript side. Validates the full Python<->JSON contract.
"""
import json
import os
import sys
import tempfile

# Isolate settings/projects/logs in a temp dir so tests never touch user data.
_ISOLATION = tempfile.mkdtemp(prefix="locforge_test_")
os.environ["LOCFORGE_SETTINGS"] = os.path.join(_ISOLATION, "settings.json")
os.environ["LOCFORGE_DATA_DIR"] = _ISOLATION

sys.path.insert(0, ".")

from bridge.ui_bridge import LocForgeBridge


def call(result: str) -> dict:
    data = json.loads(result)
    assert isinstance(data, dict), "bridge must return a JSON object"
    return data


bridge = LocForgeBridge()
failures = []


def check(name, condition, detail=""):
    status = "PASS" if condition else "FAIL"
    print(f"[{status}] {name}" + (f" — {detail}" if detail and not condition else ""))
    if not condition:
        failures.append((name, detail))


# --- encodings + logs + settings
r = call(bridge.get_supported_encodings())
check("get_supported_encodings", r["success"] and len(r["encodings"]) >= 10)
r = call(bridge.get_settings())
check("get_settings", r["success"] and r["settings"]["batch_size"] == 40, str(r)[:200])
r = call(bridge.update_settings(json.dumps({"preview_line_limit": 150})))
check("update_settings", r["success"])

# --- file state before load
r = call(bridge.get_file_state())
check("get_file_state (empty)", r["success"] and r["loaded"] is False)

# --- confirm/analyze before load must fail gracefully
r = call(bridge.confirm_file())
check("confirm_file without file -> error", r["success"] is False and r["error"])
r = call(bridge.analyze_file())
check("analyze_file without file -> error", r["success"] is False and r["error"])

# --- load the sample file directly through the app controller
data = bridge.app.select_file("tests/sample_game.txt")
check("app.select_file", data["metadata"]["name"] == "sample_game.txt")

# --- manual translation flow through bridge slots
r = call(bridge.confirm_file())
check("confirm_file", r["success"])
r = call(bridge.analyze_file())
check("analyze_file", r["success"] and r["translatable_count"] == 8, str(r)[:200])
seg_count = r["translatable_count"]

r = call(bridge.get_segments())
check("get_segments", r["success"] and len(r["segments"]) == seg_count)

# update one translation
r = call(bridge.update_translation(1, "به بازی خوش آمدید"))
check("update_translation ok", r["success"] and r["statistics"]["translated"] == 1)

# broken placeholder must fail
seg3 = call(bridge.get_segment(3))["segment"]
check("segment 3 has placeholder", "{PLAYER_NAME}" in seg3["placeholders"])
r = call(bridge.update_translation(3, "نام بازیکن: "))
check("missing placeholder -> rejected", r["success"] is False and "Placeholder" in r["error"])

# forced save is allowed (manual override)
r = call(bridge.force_update_translation(3, "نام بازیکن: {PLAYER_NAME}", True))
check("force update with real placeholder", r["success"])

# reset
r = call(bridge.reset_translation(1))
check("reset_translation", r["success"] and r["statistics"]["translated"] == 1)

# search + filter
r = call(bridge.search_segments("player", "both", False))
check("search_segments", r["success"] and r["count"] >= 2, str(r)[:120])
r = call(bridge.filter_segments("translated", ""))
check("filter_segments", r["success"] and r["count"] == 1)

# --- export preview + save
r = call(bridge.export_preview())
check("export_preview", r["success"] and r["summary"]["changed_lines"] == 1, str(r)[:200])

import tempfile, os
out_path = os.path.join(tempfile.mkdtemp(), "bridge_out.txt")
r = call(bridge.save_output(out_path))
check("save_output", r["success"] and os.path.exists(out_path))
with open(out_path, "rb") as f:
    out_bytes = f.read()
out_text = out_bytes.decode("utf-8")
check("output has restored placeholder", "{PLAYER_NAME}" in out_text)
check("output line count", len(out_text.splitlines(keepends=True)) == 11)

# --- AI settings slots (no network)
r = call(bridge.get_ai_settings())
check("get_ai_settings", r["success"] and r["current"]["batch_size"] == 40)
r = call(bridge.update_ai_settings(json.dumps({"model": "gpt-4o-mini", "batch_size": 25})))
check("update_ai_settings", r["success"])
r = call(bridge.get_ai_settings())
check("model persisted", r["current"]["model"] == "gpt-4o-mini" and r["current"]["batch_size"] == 25)

r = call(bridge.test_ai_connection())
check("test_ai_connection without key -> clear message", r["success"] and r["ok"] is False)

# --- project save/load via app controller (bypassing dialogs)
proj_path = os.path.join(tempfile.mkdtemp(), "test_project.locforge.json")
r = bridge.app.save_project(proj_path)  # app controller returns a dict
check("save_project", os.path.exists(r["path"]))

# fresh app state, then load
bridge2 = LocForgeBridge()
r = bridge2.app.load_project(proj_path)  # app controller returns a dict
check("load_project", r["project_name"] == "test_project")
check("project restores entries", len(r["segments"]) == seg_count)
translated_after = [s for s in r["segments"] if s["status"] == "translated"]
check("project restores translations", len(translated_after) == 1)

# project content roundtrip → export again from loaded project
out2 = os.path.join(tempfile.mkdtemp(), "project_out.txt")
r = call(bridge2.save_output(out2))
check("export from loaded project", r["success"] and os.path.exists(out2))
with open(out2, "rb") as f:
    out2_text = f.read().decode("utf-8")
check("project export keeps placeholder", "{PLAYER_NAME}" in out2_text)

# --- logs
r = call(bridge.get_logs())
check("get_logs", r["success"] and isinstance(r["logs"], list) and len(r["logs"]) > 0)
r = call(bridge.clear_logs())
check("clear_logs", r["success"])

# --- cancel AI when nothing running
r = call(bridge.cancel_ai_translation())
check("cancel_ai_translation idle", r["success"])

print()
if failures:
    print(f"RESULT: {len(failures)} FAILURES")
    for name, detail in failures:
        print(" -", name, detail)
    sys.exit(1)
print("RESULT: ALL BRIDGE TESTS PASSED")
