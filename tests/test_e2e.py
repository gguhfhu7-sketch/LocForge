"""End-to-end test: انتخاب فایل → تحلیل → ترجمه → ذخیره → بازسازی → مقایسه.

Runs the complete workflow exactly as the UI would drive it, through the
ApplicationController (the same layer the bridge exposes to JavaScript),
and byte-compares structure between the original and exported file.
"""

import os
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

ORIGINAL_TEXT = (
    "WELCOME TO THE GAME\n"
    "\n"
    "Press START to continue.\n"
    "Player name: {PLAYER_NAME}\n"
    "Player health: {PLAYER_HP}\n"
    "You have collected %d coins.\n"
    "Progress: 50%% complete.\n"
    "    Indented quest text.\n"
    "MISSION: Find the hidden key.\n"
    "\n"
    "Loading...\n"
    "GAME OVER"
)  # final line has NO trailing newline on purpose


@pytest.fixture
def isolated_env(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCFORGE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("LOCFORGE_SETTINGS", str(tmp_path / "data" / "settings.json"))
    return tmp_path


def _app():
    from core.application import ApplicationController

    return ApplicationController()


class TestFullWorkflow:
    def test_step1_to_step7(self, isolated_env):
        tmp = isolated_env
        source = tmp / "game_strings.txt"
        source.write_bytes(ORIGINAL_TEXT.encode("utf-8"))

        app = _app()

        # ---------- Step 1: انتخاب فایل
        data = app.select_file(str(source))
        assert data["metadata"]["name"] == "game_strings.txt"
        assert data["metadata"]["encoding"] == "utf-8"
        assert data["metadata"]["line_count"] == 12
        assert data["metadata"]["newline"] == "LF"
        assert data["metadata"]["has_final_newline"] is False

        # ---------- Step 2 (part 1): تأیید فایل
        assert app.confirm_file() is True

        # ---------- Step 2 (part 2): تحلیل متن
        analysis = app.analyze_file()
        assert analysis["total_lines"] == 12
        assert analysis["translatable_count"] == 10  # two blank lines excluded
        assert analysis["with_placeholders"] == 4    # {PLAYER_NAME},{PLAYER_HP},%d,%%
        assert analysis["empty_lines"] == 2

        # ---------- Step 3: ترجمه چند خط (با محافظت از Placeholder)
        translations = {
            1: "به بازی خوش آمدید",
            3: "برای ادامه، START را فشار بده.",
            4: "نام بازیکن: __LF_PH_0__",
            5: "سلامت بازیکن: __LF_PH_0__",
            6: "شما __LF_PH_0__ سکه جمع کردی.",
            7: "پیشرفت: ۵۰__LF_PH_0__ کامل شده.",
            9: "ماموریت: کلید پنهان را پیدا کن.",
            11: "در حال بارگذاری...",
            12: "پایان بازی",
        }
        by_line = {e["line_number"]: e for e in app.translations.entries}
        for line_number, text in translations.items():
            app.update_translation(by_line[line_number]["id"], text)

        stats = app.get_statistics()
        assert stats["translated"] == 9
        assert stats["pending"] == 1  # indented quest line left untranslated

        # ---------- Step 4: ذخیره ترجمه‌ها (پروژه) و ادامه در نشست جدید
        project_path = str(tmp / "session.locforge.json")
        saved = app.save_project(project_path)
        assert os.path.exists(saved["path"])

        app2 = _app()
        loaded = app2.load_project(saved["path"])
        assert loaded["project_name"] == "session"
        assert loaded["statistics"]["translated"] == 9

        # ---------- Step 5: بازسازی و ذخیره فایل خروجی
        output_path = str(tmp / "game_strings_translated.txt")
        summary = app2.save_output(output_path)

        # ---------- Step 6: بررسی فایل خروجی
        assert os.path.exists(output_path)
        original_bytes = source.read_bytes()
        output_bytes = open(output_path, "rb").read()
        assert output_bytes != original_bytes  # translations applied
        # source file untouched
        assert source.read_bytes() == original_bytes

        # ---------- Step 7: مقایسه خطوط و ساختار فایل اصلی با خروجی
        original_lines = original_bytes.decode("utf-8").splitlines(keepends=True)
        output_lines = output_bytes.decode("utf-8").splitlines(keepends=True)

        # 7a. same number of lines, same order
        assert len(original_lines) == len(output_lines) == 12

        # 7b. every line ending identical (CRLF/LF/Final-newline state)
        for index, (a, b) in enumerate(zip(original_lines, output_lines)):
            ending_a = a[len(a.rstrip("\r\n")):]
            ending_b = b[len(b.rstrip("\r\n")):]
            assert ending_a == ending_b, f"line {index+1} ending changed"

        # 7c. empty lines byte-identical
        assert output_lines[1] == "\n"
        assert output_lines[9] == "\n"

        # 7d. untranslated line byte-identical (indent preserved!)
        assert output_lines[7] == "    Indented quest text.\n"

        # 7e. translated lines keep indent/leading structure
        assert output_lines[0] == "به بازی خوش آمدید\n"
        assert output_lines[11] == "پایان بازی"  # no final newline, like source

        # 7f. placeholders exactly restored
        out_text = "".join(output_lines)
        assert "نام بازیکن: {PLAYER_NAME}" in out_text
        assert "سلامت بازیکن: {PLAYER_HP}" in out_text
        assert "شما %d سکه جمع کردی." in out_text
        assert "۵۰%% کامل شده." in out_text

        # 7g. no protection tokens leaked into output
        assert "__LF_PH_" not in out_text

        # 7h. summary numbers consistent
        assert summary["changed_lines"] == 9
        assert summary["line_count"] == 12

    def test_workflow_with_ai_simulation(self, isolated_env, monkeypatch):
        """Same flow but translations arrive through the AI pipeline
        (BatchProcessor with a fake provider) — verifies the on_result path
        used by the worker thread."""
        tmp = isolated_env
        source = tmp / "ai_game.txt"
        source.write_text("Hello hero\nDefeat the dragon {ENEMY}\n", encoding="utf-8")

        app = _app()
        app.select_file(str(source))
        app.confirm_file()
        app.analyze_file()

        from core.batch.batch_processor import BatchProcessor

        processor = BatchProcessor(batch_size=40)

        def translate_fn(texts):
            mapping = {
                "Hello hero": "سلام قهرمان",
                "Defeat the dragon __LF_PH_0__": "اژدهای __LF_PH_0__ را شکست بده",
            }
            return "\n".join(
                f"[{i}] {mapping.get(text, 'ترجمه: ' + text)}"
                for i, text in enumerate(texts, start=1)
            )

        summary = processor.run(
            [dict(e) for e in app.translations.entries],
            translate_fn=translate_fn,
            on_result=lambda sid, text, error: app.apply_ai_result(sid, text, error),
            on_log=lambda level, message: None,
        )

        assert summary["succeeded"] == 2
        stats = app.get_statistics()
        assert stats["translated"] == 2

        output_path = str(tmp / "ai_game_translated.txt")
        app.save_output(output_path)
        out_text = open(output_path, encoding="utf-8").read()
        assert "سلام قهرمان" in out_text
        assert "{ENEMY}" in out_text          # placeholder survived the AI path
        assert "__LF_PH_" not in out_text      # no token leaked

    def test_retry_failed_lines_via_ai_path(self, isolated_env):
        """A failed AI line (placeholder dropped) keeps status=failed and can
        be fixed manually afterwards without touching other lines."""
        tmp = isolated_env
        source = tmp / "retry.txt"
        source.write_text("HP: {HP}\nGold: {GOLD}\n", encoding="utf-8")

        app = _app()
        app.select_file(str(source))
        app.confirm_file()
        app.analyze_file()

        # AI "damages" the first line, second is fine
        app.apply_ai_result(1, None, error="placeholder dropped by model")
        app.apply_ai_result(2, "طلا: {GOLD}")

        stats = app.get_statistics()
        assert stats["failed"] == 1
        assert stats["translated"] == 1

        # manual repair of the failed line
        app.update_translation(1, "سلامتی: __LF_PH_0__")
        stats = app.get_statistics()
        assert stats["failed"] == 0
        assert stats["translated"] == 2

        output_path = str(tmp / "retry_out.txt")
        app.save_output(output_path)
        out_text = open(output_path, encoding="utf-8").read()
        assert "سلامتی: {HP}" in out_text and "طلا: {GOLD}" in out_text
