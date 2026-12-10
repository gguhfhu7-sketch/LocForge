"""Headless bridge smoke test for the First Launch Experience + project system.

Exercises every NEW project slot of the bridge (no dialogs involved):
create_project, list_projects, get_start_state, save_project_current,
rename_project, delete_project, close_project, get_project_state, preview_source_file.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

_ISOLATION = tempfile.mkdtemp(prefix="locforge_test_")
os.environ["LOCFORGE_SETTINGS"] = os.path.join(_ISOLATION, "settings.json")
os.environ["LOCFORGE_DATA_DIR"] = _ISOLATION

sys.path.insert(0, ".")

from bridge.ui_bridge import LocForgeBridge  # noqa: E402


def call(result: str) -> dict:
    return json.loads(result)


bridge = LocForgeBridge()
failures = []


def check(name, condition, detail=""):
    status = "PASS" if condition else "FAIL"
    print(f"[{status}] {name}" + (f" — {detail}" if detail and not condition else ""))
    if not condition:
        failures.append((name, detail))


# فایل بازی نمونه
source = Path(_ISOLATION) / "game.txt"
source.write_text(
    "WELCOME\n\nPress START.\nPlayer: {NAME}\nCoins: %d\nGAME OVER",
    encoding="utf-8",
)

# --- شروع: بدون پروژه
r = call(bridge.get_start_state())
check("get_start_state (empty)", r["success"] and r["has_projects"] is False)
r = call(bridge.list_projects())
check("list_projects (empty)", r["success"] and r["projects"] == [])

# --- preview_source_file: بررسی فایل بدون تغییر فضای کاری
r = call(bridge.preview_source_file(str(source)))
check("preview_source_file", r["success"] and r["metadata"]["line_count"] == 6)
r = call(bridge.get_file_state())
check("workspace untouched by preview", r["success"] and r["loaded"] is False)

# --- ساخت پروژه از ویزارد
payload = {
    "name": "BridgeTest",
    "save_path": str(Path(_ISOLATION) / "my projects" / "BridgeTest.locforge.json"),
    "source_file": str(source),
    "source_lang": "English",
    "target_lang": "فارسی",
    "description": "تست bridge",
}
r = call(bridge.create_project(json.dumps(payload)))
check("create_project", r["success"] and r["statistics"]["total"] == 5,
      str(r)[:200])
check("create_project meta", r["success"] and r["meta"]["source_lang"] == "English")
project_path = r.get("project_path", "")

# --- وضعیت پس از ساخت
r = call(bridge.get_project_state())
check("get_project_state after create",
      r["success"] and r["has_project"] and r["name"] == "BridgeTest" and
      r["meta"]["target_lang"] == "فارسی" and r["meta"]["updated_at"])

r = call(bridge.get_start_state())
check("start state has last project", r["success"] and
      r["last_project"]["name"] == "BridgeTest")
r = call(bridge.list_projects())
check("list_projects after create", r["success"] and
      len(r["projects"]) == 1 and r["projects"][0]["exists"] is True)

# --- ترجمه دستی یک خط + ذخیره سریع
r = call(bridge.get_segments())
first_id = r["segments"][0]["id"]
r = call(bridge.force_update_translation(first_id, "خوش آمدید", True))
check("force_update_translation", r["success"] and r["statistics"]["translated"] == 1)
r = call(bridge.save_project_current())
check("save_project_current (quick save)", r["success"] and
      r["statistics"]["translated"] == 1 and r["path"] == project_path)

# --- تغییر نام
r = call(bridge.rename_project("BridgeTestRenamed"))
check("rename_project", r["success"] and r["name"] == "BridgeTestRenamed")
new_path = r.get("path", "")
check("rename moved file", os.path.exists(new_path) and not os.path.exists(project_path))
r = call(bridge.list_projects())
check("registry after rename", r["success"] and r["projects"][0]["name"] == "BridgeTestRenamed")

# --- بستن پروژه و ادامه کار (open_recent_project)
r = call(bridge.close_project())
check("close_project", r["success"])
r = call(bridge.get_project_state())
check("no project after close", r["success"] and r["has_project"] is False)
r = call(bridge.open_recent_project(new_path))
check("resume project", r["success"] and r["project_name"] == "BridgeTestRenamed" and
      r["statistics"]["translated"] == 1, str(r)[:200])
r = call(bridge.get_segments())
check("translations restored", r["success"] and
      any(s["status"] == "translated" and s["translated"] == "خوش آمدید"
          for s in r["segments"]))

# --- حذف پروژه فعلی (با تأیید UI)
r = call(bridge.delete_project(new_path, True))
check("delete_project", r["success"] and r["deleted"])
check("file deleted from disk", not os.path.exists(new_path))
r = call(bridge.list_projects())
check("registry empty after delete", r["success"] and r["projects"] == [])
r = call(bridge.get_project_state())
check("workspace closed after deleting current", r["success"] and r["has_project"] is False)

# --- ایجاد مجدد برای تست autosave هنگام shutdown
payload2 = dict(payload, name="AutoSaveTest",
                save_path=str(Path(_ISOLATION) / "AutoSaveTest.locforge.json"))
r = call(bridge.create_project(json.dumps(payload2)))
check("create second project", r["success"])
bridge.force_update_translation(first_id, "پیش از خروج", True)
bridge.shutdown()  # باید autosave انجام دهد

document = json.loads(Path(_ISOLATION, "AutoSaveTest.locforge.json").read_text(encoding="utf-8"))
translated = [e for e in document["entries"] if e["status"] == "translated"]
check("autosave on shutdown wrote translation", len(translated) == 1)

print()
if failures:
    print(f"{len(failures)} FAILURES")
    sys.exit(1)
print("ALL BRIDGE PROJECT TESTS PASSED")
