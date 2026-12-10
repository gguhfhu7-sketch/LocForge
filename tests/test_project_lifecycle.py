"""Project lifecycle tests — the full First-Launch-Experience backend:

wizard create → registry → quick save → save-as → rename → close →
restart (new controller) → resume → delete. Uses the exact same
ApplicationController layer the bridge exposes to JavaScript.
"""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

GAME_TEXT = (
    "WELCOME TO THE GAME\n"
    "\n"
    "Press START to continue.\n"
    "Player name: {PLAYER_NAME}\n"
    "MISSION: Find the hidden key.\n"
    "Loading...\n"
    "GAME OVER"
)


@pytest.fixture
def isolated_env(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCFORGE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("LOCFORGE_SETTINGS", str(tmp_path / "data" / "settings.json"))
    return tmp_path


def _app():
    from core.application import ApplicationController

    return ApplicationController()


class TestCreateProject:
    def test_create_full_pipeline(self, isolated_env):
        tmp = isolated_env
        source = tmp / "game.txt"
        source.write_text(GAME_TEXT, encoding="utf-8")
        save_path = tmp / "projects" / "MyGame.locforge.json"

        app = _app()
        data = app.create_project(
            "MyGame", str(save_path), str(source),
            source_lang="English", target_lang="فارسی",
            description="نسخه آزمایشی",
        )

        # ---------- پروژه ذخیره شد
        assert save_path.exists()
        document = json.loads(save_path.read_text(encoding="utf-8"))
        assert document["format"] == "locforge-project"
        assert document["project_name"] == "MyGame"
        assert document["meta"]["source_lang"] == "English"
        assert document["meta"]["target_lang"] == "فارسی"
        assert document["meta"]["description"] == "نسخه آزمایشی"

        # ---------- تحلیل واقعی انجام شده است
        assert data["statistics"]["total"] > 0
        assert len(data["segments"]) == data["statistics"]["total"]
        assert data["project_name"] == "MyGame"
        assert data["project_path"] == str(save_path.resolve())

        # ---------- ثبت در رجیستری
        projects = app.list_projects()
        assert len(projects) == 1
        assert projects[0]["name"] == "MyGame"
        assert projects[0]["exists"] is True
        assert projects[0]["source_lang"] == "English"

        # ---------- وضعیت شروع: پروژه آخر
        start = app.get_start_state()
        assert start["has_projects"] is True
        assert start["last_project"]["path"] == str(save_path.resolve())

    def test_create_without_save_path_uses_default_dir(self, isolated_env):
        tmp = isolated_env
        source = tmp / "game.txt"
        source.write_text(GAME_TEXT, encoding="utf-8")

        app = _app()
        data = app.create_project("DefaultDir", "", str(source))
        assert data["project_path"].endswith(".locforge.json")
        assert "projects" in data["project_path"]
        assert os.path.exists(data["project_path"])

    def test_create_validation_errors(self, isolated_env):
        tmp = isolated_env
        source = tmp / "game.txt"
        source.write_text(GAME_TEXT, encoding="utf-8")
        app = _app()

        from core.utils.exceptions import LocForgeError

        with pytest.raises(LocForgeError):
            app.create_project("", str(tmp / "x.locforge.json"), str(source))
        with pytest.raises(LocForgeError):
            app.create_project("X", str(tmp / "x.locforge.json"), str(tmp / "missing.txt"))

    def test_create_closes_previous_workspace(self, isolated_env):
        tmp = isolated_env
        source = tmp / "game.txt"
        source.write_text(GAME_TEXT, encoding="utf-8")

        app = _app()
        app.create_project("First", "", str(source))
        second = app.create_project("Second", "", str(source))
        assert app.project_state()["name"] == "Second"
        assert len(app.list_projects()) == 2
        assert second["statistics"]["total"] > 0


class TestSaveVariants:
    def _make(self, tmp):
        source = tmp / "game.txt"
        source.write_text(GAME_TEXT, encoding="utf-8")
        app = _app()
        return app, app.create_project("SaveTest", "", str(source))

    def test_quick_save_updates_in_place(self, isolated_env):
        tmp = isolated_env
        app, data = self._make(tmp)

        # یک ترجمه دستی اضافه کن و سریع ذخیره کن
        segment = data["segments"][0]
        app.update_translation(segment["id"], "ترجمه آزمایشی", force=True)
        result = app.save_project(None)  # quick save
        assert result["path"] == data["project_path"]
        assert result["statistics"]["translated"] == 1

        document = json.loads(app.project_state()["path"] and
                              open(app.project_state()["path"], encoding="utf-8").read())
        translated = [e for e in document["entries"] if e["status"] == "translated"]
        assert len(translated) == 1
        assert document["meta"]["source_file"]  # meta حفظ شده

    def test_save_as_creates_new_file_and_switches(self, isolated_env):
        tmp = isolated_env
        app, data = self._make(tmp)
        new_path = tmp / "projects" / "SaveTest_v2.locforge.json"
        result = app.save_project_as(str(new_path))
        assert new_path.exists()
        assert app.project_state()["path"] == str(new_path.resolve())
        assert app.project_state()["name"] == "SaveTest_v2"
        assert len(app.list_projects()) == 2  # نسخه اول هم سر جایش است

    def test_autosave_on_exit(self, isolated_env):
        tmp = isolated_env
        app, data = self._make(tmp)
        segment = data["segments"][0]
        app.update_translation(segment["id"], "ذخیره هنگام خروج", force=True)
        result = app.autosave_current_project()
        assert result is not None
        assert result["statistics"]["translated"] == 1


class TestRename:
    def test_rename_file_registry_and_state(self, isolated_env):
        tmp = isolated_env
        source = tmp / "game.txt"
        source.write_text(GAME_TEXT, encoding="utf-8")
        app = _app()
        data = app.create_project("OldName", "", str(source))
        old_path = data["project_path"]

        result = app.rename_project("NewName")
        new_path = result["path"]
        assert os.path.exists(new_path)
        assert not os.path.exists(old_path)
        assert app.project_state()["name"] == "NewName"

        entry = app.registry.get(new_path)
        assert entry["name"] == "NewName"

        # پروژه با نام جدید دوباره باز می‌شود
        app2 = _app()
        loaded = app2.load_project(new_path)
        assert loaded["project_name"] == "NewName"

    def test_rename_rejects_empty_and_duplicate(self, isolated_env):
        tmp = isolated_env
        source = tmp / "game.txt"
        source.write_text(GAME_TEXT, encoding="utf-8")
        app = _app()
        app.create_project("A", "", str(source))
        app.create_project("B", "", str(source))  # B فعلی است

        from core.utils.exceptions import ProjectError

        with pytest.raises(ProjectError):
            app.rename_project("")
        with pytest.raises(ProjectError):
            app.rename_project("A")  # فایل A وجود دارد


class TestCloseAndResume:
    def test_close_project_resets_state(self, isolated_env):
        tmp = isolated_env
        source = tmp / "game.txt"
        source.write_text(GAME_TEXT, encoding="utf-8")
        app = _app()
        app.create_project("Closable", "", str(source))
        assert app.project_state()["has_project"] is True

        app.close_project()
        state = app.project_state()
        assert state["has_project"] is False
        assert state["file_loaded"] is False
        # اما فایل پروژه همچنان روی دیسک است
        assert app.list_projects()[0]["exists"] is True

    def test_restart_and_resume_keeps_translations(self, isolated_env):
        tmp = isolated_env
        source = tmp / "game.txt"
        source.write_text(GAME_TEXT, encoding="utf-8")
        path = None

        # نشست اول: ساخت + ترجمه + ذخیره خودکار هنگام بستن
        app1 = _app()
        data = app1.create_project("Resume", "", str(source))
        path = data["project_path"]
        app1.update_translation(data["segments"][0]["id"], "سلام بازیکن", force=True)
        app1.autosave_current_project()

        # نشست دوم (اجرای مجدد برنامه): پروژه از رجیستری بازیابی می‌شود
        app2 = _app()
        start = app2.get_start_state()
        assert start["has_projects"] is True
        assert start["last_project"]["path"] == str(__import__("pathlib").Path(path).resolve())

        loaded = app2.load_project(path)
        assert loaded["statistics"]["total"] == data["statistics"]["total"]
        assert loaded["statistics"]["translated"] == 1
        translated = [s for s in loaded["segments"] if s["status"] == "translated"]
        assert translated and translated[0]["translated"] == "سلام بازیکن"
        # متادیتای ویزارد هم حفظ شده
        assert loaded["meta"].get("name") == "Resume"

    def test_missing_project_file_flagged(self, isolated_env):
        tmp = isolated_env
        source = tmp / "game.txt"
        source.write_text(GAME_TEXT, encoding="utf-8")
        app = _app()
        data = app.create_project("Ghost", "", str(source))
        os.remove(data["project_path"])

        projects = app.list_projects()
        assert projects[0]["exists"] is False


class TestDelete:
    def test_delete_removes_file_and_registry(self, isolated_env):
        tmp = isolated_env
        source = tmp / "game.txt"
        source.write_text(GAME_TEXT, encoding="utf-8")
        app = _app()
        data = app.create_project("Doomed", "", str(source))
        assert os.path.exists(data["project_path"])

        app.delete_project(data["project_path"], delete_file=True)
        assert not os.path.exists(data["project_path"])
        assert app.list_projects() == []
        assert app.project_state()["has_project"] is False  # پروژه فعلی هم بسته شد
        assert app.get_start_state()["has_projects"] is False

    def test_delete_other_project_keeps_current(self, isolated_env):
        tmp = isolated_env
        source = tmp / "game.txt"
        source.write_text(GAME_TEXT, encoding="utf-8")
        app = _app()
        first = app.create_project("Keep", "", str(source))
        second = app.create_project("Remove", "", str(source))

        app.delete_project(first["project_path"], delete_file=True)
        assert app.project_state()["name"] == "Remove"  # پروژه فعلی دست‌نخورده
        assert not os.path.exists(first["project_path"])
        assert os.path.exists(second["project_path"])


class TestRegistryPersistence:
    def test_registry_survives_restart(self, isolated_env):
        tmp = isolated_env
        source = tmp / "game.txt"
        source.write_text(GAME_TEXT, encoding="utf-8")
        app = _app()
        data = app.create_project("Persist", "", str(source),
                                  source_lang="Japanese", target_lang="فارسی",
                                  description="تست پایداری")
        del app

        app2 = _app()  # شبیه‌سازی اجرای مجدد برنامه
        projects = app2.list_projects()
        assert len(projects) == 1
        assert projects[0]["name"] == "Persist"
        assert projects[0]["description"] == "تست پایداری"
        assert projects[0]["source_lang"] == "Japanese"

    def test_last_project_most_recent(self, isolated_env):
        tmp = isolated_env
        source = tmp / "game.txt"
        source.write_text(GAME_TEXT, encoding="utf-8")
        app = _app()
        app.create_project("P1", "", str(source))
        app.create_project("P2", "", str(source))
        # P2 آخرین ساخته‌شده است؛ با باز کردن P1، آخرین پروژه می‌شود
        p1 = [p for p in app.list_projects() if p["name"] == "P1"][0]
        app.load_project(p1["path"])
        assert app.get_start_state()["last_project"]["name"] == "P1"


class TestOldFormatCompatibility:
    def test_v2_project_still_loads(self, isolated_env, tmp_path):
        # یک پروژه با فرمت قدیمی (بدون meta) بساز — پروژه‌های کاربران قدیمی نشکنند
        tmp = isolated_env
        source = tmp / "game.txt"
        source.write_text(GAME_TEXT, encoding="utf-8")
        app = _app()
        data = app.create_project("Old", "", str(source))
        document = json.loads(open(data["project_path"], encoding="utf-8").read())
        document["version"] = 2
        document.pop("meta", None)
        open(data["project_path"], "w", encoding="utf-8").write(
            json.dumps(document, ensure_ascii=False)
        )

        app2 = _app()
        loaded = app2.load_project(data["project_path"])
        assert loaded["project_name"] == "Old"
        assert loaded["statistics"]["total"] > 0
        assert loaded["meta"] == {}
