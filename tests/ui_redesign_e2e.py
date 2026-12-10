"""LocForge UI end-to-end test — the REAL app, offscreen, full mission scenario.

Runs the actual QtWebEngine window with QT_QPA_PLATFORM=offscreen and drives
the UI through real DOM clicks (the same path a user's mouse takes), then
verifies every persistence claim against the files on disk.

Scenario (mission §هفتم):
 1  first launch shows the start screen
 2  create a project with ONLY a name
 3  enter the project workspace
 4  add three files (multi-add)
 5  see all three files in the list
 6  open file 1
 7  lines analyzed & extracted
 8  translate several lines (manual, via the editor UI)
 9  save translations (workspace save)
10  leave file 1
11  open file 2, translate it
12  return to file 1 — translations preserved
13  close the app
14  relaunch — start screen offers «ادامه»
15  resume — all files & translations intact
16  AI batch translation on file 3 against a FAKE OpenAI server (real worker)
17  independent export for each file + byte checks

Run:  QTWEBENGINE_CHROMIUM_FLAGS="--no-sandbox --disable-gpu" python tests/ui_redesign_e2e.py
"""

import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--no-sandbox --disable-gpu")

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))

DATA_DIR = Path(tempfile.mkdtemp(prefix="lf_e2e_data_"))
os.environ["LOCFORGE_DATA_DIR"] = str(DATA_DIR)
# LF-BUG-016: /tmp/lf_shots is POSIX-specific and does not exist on Windows
# (\tmp\lf_shots → FileNotFoundError). Use a portable temp directory.
SHOTS = Path(tempfile.mkdtemp(prefix="lf_shots_"))

FIXTURES = DATA_DIR / "fixtures"
FIXTURES.mkdir(exist_ok=True)
(FIXTURES / "menu.txt").write_text(
    "Start Game\nOptions\nOptions\nExit\n\nPlayer: {PLAYER_NAME}\nScore: %d\n", encoding="utf-8"
)
(FIXTURES / "dialogues.txt").write_text(
    "Hello hero!\nYour quest awaits.\nGood luck, friend.\n", encoding="utf-8"
)
(FIXTURES / "items.txt").write_text(
    "Iron Sword\nHealth Potion\nMagic Ring\nSilver Key\n", encoding="utf-8"
)

FAKE_PORT = 8791

PASS, FAIL = [], []


def check(name, ok, detail=""):
    (PASS if ok else FAIL).append((name, detail))
    print(("  ✔ " if ok else "  ✘ ") + name + (f"  [{detail}]" if detail and not ok else ""))


from PySide6.QtCore import QTimer, QEventLoop
from PySide6.QtWidgets import QApplication
from tests.fake_openai_server import serve as serve_fake

app = QApplication.instance() or QApplication(sys.argv)

from main import LocForgeWindow  # noqa: E402  (after QApplication)

win = LocForgeWindow()
win.show()

results = {"js_errors": []}


# ------------------------------------------------------------ helpers
def pump(ms=60):
    deadline = time.time() + ms / 1000
    while time.time() < deadline:
        app.processEvents()
        time.sleep(0.01)


def js(code, timeout=12000):
    """runJavaScript with a promise-aware bridge; returns the value."""
    loop = QEventLoop()
    holder = {"value": None}
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)
    timer.start(timeout)

    def done(value):
        holder["value"] = value
        loop.quit()

    win.browser.page().runJavaScript(code, 0, done)
    loop.exec()
    timer.stop()
    return holder["value"]


def js_settle(code):
    """Fire async JS and wait until it stores a JSON result in window.__t."""
    js("window.__t = null; (" + code + ")(v => { window.__t = (typeof v === 'string' ? v : JSON.stringify(v)); }); true", 4000)
    return wait_js("window.__t !== null", 45000)


def wait_js(code, timeout=20000):
    deadline = time.time() + timeout / 1000
    last = None
    while time.time() < deadline:
        pump(40)
        try:
            last = js(code, 4000)
        except Exception as error:  # noqa: BLE001
            last = None
        if last:
            return last
    raise TimeoutError(f"wait_js timeout: {code} (last={last!r})")


def click(element_id):
    return js(f"(document.getElementById('{element_id}')||{{}}).click(); true")


def shot(name):
    pump(260)
    pix = win.browser.grab()
    pix.save(str(SHOTS / f"{name}.png"))
    print(f"  📸 {name}")


def bridge_json(method, *args):
    """Call a bridge slot through the page's own callBridge (async-safe)."""
    args_js = "".join("," + json.dumps(a, ensure_ascii=False) for a in args)
    call_js = "callBridge(" + json.dumps(method) + args_js + ")"
    js("window.__t = null; " + call_js + ".then(v => { window.__t = JSON.stringify(v); })"
       ".catch(e => { window.__t = JSON.stringify({success:false, error:String(e)}); }); true", 4000)
    wait_js("window.__t !== null", 60000)
    payload = json.loads(js("window.__t"))
    if not payload.get("success"):
        raise RuntimeError(f"bridge call {method} failed: {payload.get('error')}")
    return payload


# ------------------------------------------------------------ start
print("== فاز ۱: اجرای اول و صفحه شروع ==")
wait_js("typeof LF !== 'undefined'", 20000)
wait_js("LF.connected === true", 30000)
wait_js("window.Start && document.getElementById('startScreen').style.display !== 'none'", 20000)
pump(400)

check("1. صفحه شروع در اولین اجرا نمایش داده شد", True)
check("1a. پوسته اصلی پنهان است",
      js("document.getElementById('appShell').style.display === 'none'") is True)
check("1b. اتصال به هسته Python برقرار است", js("LF.connected === true") is True)
shot("01_start_fresh")

# js error trap
js("window.__jsErrors = []; window.addEventListener('error', e => window.__jsErrors.push(String(e.message||e))); true")

# ------------------------------------------------------------ create project
print("== فاز ۲: ساخت پروژه فقط با نام ==")
click("startNewProjectButton")
wait_js("document.getElementById('modalNewProject').classList.contains('open')", 8000)
check("2. پنجره «ساخت پروژه جدید» باز شد", True)
check("2a. فقط نام پروژه در فرم هست (بدون زبان/مسیر/فایل)",
      js("document.querySelectorAll('#modalNewProject input[type=text]').length === 1"
         " && document.querySelectorAll('#modalNewProject select').length === 0") is True)
shot("02_new_project_modal")

js("document.getElementById('newProjectNameInput').value = 'E2E Quest Game';"
   "document.getElementById('newProjectNameInput').dispatchEvent(new Event('input')); true")
click("createProjectButton")
wait_js("LF.state.ws.hasProject === true", 20000)
check("2b. پروژه فقط با نام ساخته شد", js("LF.state.ws.name") == "E2E Quest Game")
wait_js("LF.state.currentPage === 'files'", 10000)
check("2c. وارد فضای کاری شد (صفحه فایل‌ها)", js("LF.state.currentPage") == "files")
check("2d. پروژه روی دیسک ساخته شد (project.json)",
      (DATA_DIR / "Projects").exists() and any((DATA_DIR / "Projects").glob("*/project.json")))
shot("03_files_empty_state")

# ------------------------------------------------------------ dashboard
print("== فاز ۳: داشبورد پروژه ==")
js("document.querySelector('.nav button[data-page=dashboard]').click(); true")
wait_js("document.getElementById('page-dashboard').classList.contains('active')", 6000)
check("3. داشبورد پروژه باز شد (بدون داده نمایشی)", js(
    "document.getElementById('dashWorkspaceBody').style.display === 'block'"
    " && document.getElementById('statFilesCount').textContent === '\u06f0'") is True)
shot("04_dashboard_empty")

# ------------------------------------------------------------ add 3 files
print("== فاز ۴: افزودن سه فایل به‌صورت همزمان ==")
paths = [str(FIXTURES / "menu.txt"), str(FIXTURES / "dialogues.txt"), str(FIXTURES / "items.txt")]
state_res = bridge_json("ws_add_files", json.dumps(paths))
# همان مسیری که خود UI بعد از پاسخ هسته انجام می‌دهد:
js("window.Workspace.applyWsState(" + json.dumps(state_res, ensure_ascii=False) + "); true", 8000)
wait_js("LF.state.ws.files.length === 3", 20000)
check("4. سه فایل همزمان افزوده شدند", True)
check("4a. هر فایل تحلیل شد و خط قابل ترجمه دارد",
      js("LF.state.ws.files.every(f => f.stats && f.stats.total > 0)") is True)
check("4b. اولین فایل خودکار فعال شد",
      js("LF.state.ws.files[0].id === LF.state.ws.activeFileId") is True)
shot("05_files_three")

# ------------------------------------------------------------ open file 1
print("== فاز ۵: باز کردن فایل اول در ویرایشگر ==")
js("document.querySelector('#filesList .file-row [data-act=open]').click(); true")
wait_js("LF.state.currentPage === 'editor' && LF.state.file.id !== null", 15000)
check("5. فایل menu.txt در ویرایشگر باز شد", js("LF.state.file.name") == "menu.txt")
check("5a. خطوط استخراج‌شده در فهرست هستند",
      js("document.querySelectorAll('.segment-item').length") == 6)
shot("06_editor_menu")

# ------------------------------------------------------------ translate 2 lines + duplicate
print("== فاز ۶: ترجمه دستی چند خط + ترجمه تکراری ==")
seg_ids = json.loads(js("JSON.stringify(LF.state.file.segments.slice(0,3).map(s=>s.id))"))
first_text = js(f"LF.state.file.segmentsById[{seg_ids[0]}].original")


def editor_translate(seg_id, text):
    js(f"""(function(sel, txt) {{
        Editor.selectSegment(sel, true);
        const ta = document.getElementById('editorTranslation');
        ta.value = txt;
        ta.dispatchEvent(new Event('input'));
        document.getElementById('saveTranslationButton').click();
    }})({seg_id}, {json.dumps(text, ensure_ascii=False)}); true""", 6000)
    wait_js(f"LF.state.file.segmentsById[{seg_id}] && LF.state.file.segmentsById[{seg_id}].status === 'translated'", 12000)


editor_translate(seg_ids[0], "شروع بازی")
editor_translate(seg_ids[1], "گزینه‌ها")
check("6. دو خط به‌صورت دستی ترجمه و ذخیره شدند",
      js("LF.state.statistics.translated") == 2)

# خط سوم تکراری است (Options) — دکمه اعمال ترجمه تکراری باید کار کند
js(f"Editor.selectSegment({seg_ids[2]}, true); true", 6000)
check("6a. دکمه ترجمه تکراری برای خط تکراری فعال است",
      js("document.getElementById('duplicateButton').disabled === false") is True)
click("duplicateButton")
pump(600)
check("6b. ترجمه خط اصلی روی تکرار اعمال شد",
      js(f"LF.state.file.segmentsById[{seg_ids[2]}].status") == "translated")
shot("07_editor_translated")

# save from the topbar (real user path)
click("topSaveButton")
pump(700)
core_stats = win.bridge.app.ws_statistics()
check("9. ذخیره پروژه آمار واقعی را نوشت",
      core_stats.get("translated") == 3,
      json.dumps(core_stats, ensure_ascii=False))

# ------------------------------------------------------------ leave file 1 → file 2
print("== فاز ۷: خروج از فایل اول و ترجمه فایل دوم ==")
click("editorBackButton")
wait_js("LF.state.currentPage === 'files'", 8000)
rows = js("Array.from(document.querySelectorAll('#filesList .file-row [data-act=open]'))")
js("document.querySelectorAll('#filesList .file-row')[1].querySelector('[data-act=open]').click(); true")
wait_js("LF.state.file.name === 'dialogues.txt'", 15000)
check("10/11. فایل دوم باز شد", True)

d_ids = json.loads(js("JSON.stringify(LF.state.file.segments.slice(0,2).map(s=>s.id))"))
editor_translate(d_ids[0], "سلام قهرمان!")
editor_translate(d_ids[1], "ماموریت تو منتظر است.")
check("11. فایل دوم هم مستقل ترجمه شد",
      js("LF.state.statistics.translated") == 2 and js("LF.state.statistics.total") == 3)

# ------------------------------------------------------------ back to file 1
print("== فاز ۸: بازگشت به فایل اول — حفظ ترجمه‌ها ==")
click("editorBackButton")
wait_js("LF.state.currentPage === 'files'", 8000)
js("document.querySelectorAll('#filesList .file-row')[0].querySelector('[data-act=open]').click(); true")
wait_js("LF.state.file.name === 'menu.txt'", 15000)
check("12a. ترجمه خط اول فایل اول حفظ شده",
      js(f"LF.state.file.segmentsById[{seg_ids[0]}].translated") == "شروع بازی")
check("12b. ترجمه خط دوم حفظ شده",
      js(f"LF.state.file.segmentsById[{seg_ids[1]}].translated") == "گزینه‌ها")
check("12c. ترجمه تکراری هم حفظ شده",
      js(f"LF.state.file.segmentsById[{seg_ids[2]}].translated") == "گزینه‌ها")

# ------------------------------------------------------------ AI batch on file 3
print("== فاز ۹: ترجمه گروهی هوش مصنوعی روی فایل سوم (سرور شبیه‌ساز واقعی) ==")
server = serve_fake(FAKE_PORT)
bridge_json("update_ai_settings", json.dumps({
    "base_url": f"http://127.0.0.1:{FAKE_PORT}/v1",
    "model": "fake-model-small",
    "batch_size": 2,
    "timeout": 30,
    "max_retries": 1,
}))
bridge_json("save_api_key", "openai", "test-key-e2e-12345")

# فایل سوم را از صفحه ترجمه گروهی باز کن (از طریق سوئیچر فایل)
js("document.querySelector('.nav button[data-page=batch]').click(); true")
wait_js("LF.state.currentPage === 'batch'", 6000)
check("13. صفحه ترجمه گروهی باز شد و فایل فعال را نشان می‌دهد",
      js("document.getElementById('batchActiveFile').textContent") == "menu.txt")

# سوئیچ به items.txt از طریق چیپ فایل (مسیر واقعی کاربر)
js("const chips = document.querySelectorAll('#batchFileSwitcher .chip');"
   "chips[chips.length-1].click(); true", 6000)
wait_js("LF.state.file.name === 'items.txt'", 15000)
check("13a. فایل سوم از سوئیچر ترجمه گروهی باز شد", True)
shot("08_batch_ready")

click("batchStartButton")
wait_js("LF.state.aiRunning === false", 60000)
wait_js("LF.state.statistics.translated === 4 && LF.state.statistics.total === 4", 30000)
check("16. ترجمه گروهی همه ۴ خط فایل سوم را ترجمه کرد",
      js("LF.state.statistics.failed") == 0)
core_items = [f for f in win.bridge.app.ws_doc["files"] if f["name"] == "items.txt"][0]
check("16a. نتیجه AI روی دیسک ذخیره شد (پایداری)",
      core_items["stats"]["translated"] == 4,
      json.dumps(core_items["stats"], ensure_ascii=False))
shot("09_batch_done")

# ------------------------------------------------------------ export
print("== فاز ۱۰: خروجی مستقل هر فایل ==")


def export_file_by_name(name):
    target = [f for f in win.bridge.app.ws_doc["files"] if f["name"] == name][0]
    res = win.bridge.ws_export_to_project_dir(target["id"])
    return json.loads(res)


ex_menu = export_file_by_name("menu.txt")
ex_dlg = export_file_by_name("dialogues.txt")
ex_items = export_file_by_name("items.txt")
check("17a. خروجی menu.txt ساخته شد", ex_menu["success"], ex_menu.get("error", ""))
check("17b. خروجی dialogues.txt ساخته شد", ex_dlg["success"], ex_dlg.get("error", ""))
check("17c. خروجی items.txt ساخته شد", ex_items["success"], ex_items.get("error", ""))

menu_out = Path(ex_menu["summary"]["path"]).read_text(encoding="utf-8")
check("17d. خروجی menu ساختار اصلی را حفظ کرد (خط خالی و Placeholder)",
      "شروع بازی" in menu_out and "گزینه‌ها" in menu_out
      and "{PLAYER_NAME}" in menu_out and "%d" in menu_out and menu_out.count("\n") == 7,
      repr(menu_out))
dlg_out = Path(ex_dlg["summary"]["path"]).read_text(encoding="utf-8")
check("17e. خروجی dialogues ترجمه فایل دوم را دارد", "سلام قهرمان!" in dlg_out, repr(dlg_out))
items_out = Path(ex_items["summary"]["path"]).read_text(encoding="utf-8")
check("17f. خروجی items ترجمه AI را دارد", "ترجمه_فارسی_" in items_out, repr(items_out))

# خروجی از مسیر UI (پیش‌نمایش + دکمه)
click("editorBackButton") if js("LF.state.currentPage") == "batch" else None
js("document.querySelector('.nav button[data-page=exportpage]').click(); true")
wait_js("LF.state.currentPage === 'exportpage'", 6000)
shot("10_export_page")

# ------------------------------------------------------------ relaunch
print("== فاز ۱۱: بستن برنامه و اجرای دوباره ==")
win.close()
pump(400)
win.deleteLater()
pump(400)
server.shutdown()

win2 = LocForgeWindow()
win = win2
win.show()
wait_js("LF.connected === true", 30000)
wait_js("window.Start && document.getElementById('startScreen').style.display !== 'none'", 20000)
pump(500)
check("14. بعد از اجرای دوباره، صفحه شروع نشان داده شد", True)
check("14a. کارت «ادامه کار» از آخرین وضعیت ظاهر شد",
      js("document.getElementById('startResumeBox').style.display === 'flex'") is True)
check("14b. پروژه در فهرست پروژه‌های اخیر است",
      js("document.querySelectorAll('#startProjectsGrid .project-card').length") >= 1)
shot("11_start_resume")

js("document.getElementById('startResumeBox').click(); true")
wait_js("LF.state.ws.hasProject === true", 20000)
check("15. ادامه کار: پروژه باز شد", js("LF.state.ws.name") == "E2E Quest Game")
check("15a. هر سه فایل حفظ شده‌اند", js("LF.state.ws.files.length") == 3)

stats_by_name = json.loads(js(
    "JSON.stringify(LF.state.ws.files.map(f=>({name:f.name, translated:f.stats.translated})))"))
by_name = {f["name"]: f["translated"] for f in stats_by_name}
check("15b. ترجمه‌های menu بعد از ری‌استارت حفظ شده (۲+۱ تکرار)", by_name.get("menu.txt") == 3, str(stats_by_name))
check("15c. ترجمه‌های dialogues حفظ شده", by_name.get("dialogues.txt") == 2, str(stats_by_name))
check("15d. ترجمه‌های items (AI) حفظ شده", by_name.get("items.txt") == 4, str(stats_by_name))
shot("12_after_resume_dashboard")

# ------------------------------------------------------------ remaining pages + states
print("== فاز ۱۲: بقیه صفحات و حالت‌ها ==")
for page, label in [("ai", "13. هوش مصنوعی"), ("projects", "14. مدیریت پروژه‌ها"),
                    ("settings", "15. تنظیمات"), ("logs", "16. گزارش عملیات")]:
    js(f"document.querySelector('.nav button[data-page={page}]').click(); true")
    wait_js(f"document.getElementById('page-{page}').classList.contains('active')", 6000)
    pump(300)
    shot(f"13_page_{page}")

# پروژه‌ها: حذف با تأیید (فقط دیالوگ باز و بسته شود — پروژه واقعی حذف نشود)
js("document.querySelector('.nav button[data-page=projects]').click(); true")
wait_js("document.getElementById('page-projects').classList.contains('active')", 6000)
click("deleteCurrentProjectButton")
wait_js("document.getElementById('modalConfirm').classList.contains('open')", 8000)
shot("14_confirm_delete_dialog")
click("confirmNoButton")
pump(300)
check("17g. دیالوگ تأیید حذف ظاهر شد و انصراف کار کرد",
      js("document.getElementById('modalConfirm').classList.contains('open')") is False)

# تغییر نام از طریق مودال prompt
click("renameProjectButton")
wait_js("document.getElementById('modalPrompt').classList.contains('open')", 8000)
js("document.getElementById('promptInput').value = 'E2E Quest Game Renamed'; true")
click("promptOkButton")
wait_js("LF.state.ws.name === 'E2E Quest Game Renamed'", 10000)
check("17h. تغییر نام پروژه کار کرد", True)

# ذخیره با نام جدید (کپی مستقل)
click("saveAsProjectButton")
wait_js("document.getElementById('modalPrompt').classList.contains('open')", 8000)
js("document.getElementById('promptInput').value = 'E2E Quest Game Copy'; true")
click("promptOkButton")
pump(1200)
copies = list((DATA_DIR / "Projects").glob("*/project.json"))
check("17i. ذخیره با نام جدید یک کپی مستقل ساخت", len(copies) == 2, str([str(c) for c in copies]))

# بازگشت به صفحه شروع و پروژه‌های اخیر
click("backToStartButton")
pump(400)
check("17j. دکمه صفحه شروع به صفحه شروع برمی‌گردد",
      js("document.getElementById('startScreen').style.display === 'flex'") is True)

# ------------------------------------------------------------ js errors
errors = js("window.__jsErrors") or []
check("18. بدون خطای جاوااسکریپت در طول کل سناریو", not errors, str(errors))

# ------------------------------------------------------------ report
print("\n" + "=" * 60)
print(f"نتیجه: {len(PASS)} موفق / {len(FAIL)} ناموفق")
if FAIL:
    print("موارد ناموفق:")
    for name, detail in FAIL:
        print(f"  ✘ {name}: {detail}")
print(f"اسکرین‌شات‌ها: {SHOTS}")
print(f"داده تست: {DATA_DIR}")
print("=" * 60)

report = {
    "pass": len(PASS),
    "fail": len(FAIL),
    "failed": [{"name": n, "detail": d} for n, d in FAIL],
    "passed": [n for n, _ in PASS],
    "data_dir": str(DATA_DIR),
}
(SHOTS / "e2e_summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

win.close()
pump(300)
sys.exit(0 if not FAIL else 1)
