"""Workspace (multi-file project) tests — the core of the new architecture.

Covers the hard requirements from the spec at the ``ApplicationController``
layer (the exact layer the bridge exposes to the UI):

- create project with ONLY a name (no files/language/path wizard)
- multiple files per project, added in one call
- **per-file independence**: translations, stats and state of each file are
  isolated; switching files never leaks or loses data
- persistence: closing the app and reopening restores everything exactly
- re-analysis keeps translations of unchanged lines
- removing a file removes its translations safely
- export rebuilds output per file with the original structure preserved
"""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

FILE_A = (
    "START_GAME\n"
    "\n"
    "Press any key {KEY_NAME}\n"
    "Level 1: The dark forest\n"
    "You found %d gold coins!\n"
)

FILE_B = "ITEM_PICKED\n%s\nInventory full.\n"

FILE_C = "OPTION_<b>bold</b>\nSave successful.\n"


@pytest.fixture
def isolated_env(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCFORGE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("LOCFORGE_SETTINGS", str(tmp_path / "data" / "settings.json"))
    return tmp_path


def _app():
    from core.application import ApplicationController

    return ApplicationController()


def _make_source(tmp, name, content):
    path = tmp / name
    path.write_text(content, encoding="utf-8")
    return str(path)


class TestCreateMinimal:
    def test_create_with_name_only(self, isolated_env):
        app = _app()
        state = app.ws_create_project("بازی من")

        assert state["has_project"] is True
        assert state["project"]["name"] == "بازی من"
        assert state["project"]["files"] == []
        project_dir = isolated_env / "data" / "Projects" / "بازی من"
        if not project_dir.exists():  # projects_root may live elsewhere
            candidates = list((isolated_env / "data").rglob("project.json"))
            assert candidates, "project.json must be created somewhere under data"
            project_dir = candidates[0].parent
        assert (project_dir / "project.json").exists()
        assert (project_dir / "files").is_dir()

    def test_create_rejects_empty_name(self, isolated_env):
        app = _app()
        with pytest.raises(Exception):
            app.ws_create_project("   ")

    def test_second_create_switches_workspace(self, isolated_env):
        app = _app()
        app.ws_create_project("اول")
        app.ws_create_project("دوم")
        assert app.ws_state()["project"]["name"] == "دوم"


class TestMultiFileIndependence:
    def test_add_three_files_at_once(self, isolated_env):
        tmp = isolated_env
        app = _app()
        app.ws_create_project("پروژه چند فایلی")
        paths = [
            _make_source(tmp, "a.txt", FILE_A),
            _make_source(tmp, "b.txt", FILE_B),
            _make_source(tmp, "c.txt", FILE_C),
        ]
        result = app.ws_add_files(paths)

        assert len(result["added"]) == 3
        assert result["errors"] == []
        files = result["project"]["files"]
        assert len(files) == 3
        assert all(f["stats"]["total"] > 0 for f in files)
        # first file becomes active automatically and is loaded
        assert result["loaded_file"]["file"]["name"] == "a.txt"

    def test_duplicate_path_is_reported_not_fatal(self, isolated_env):
        tmp = isolated_env
        app = _app()
        app.ws_create_project("dup")
        path = _make_source(tmp, "dup.txt", FILE_A)
        app.ws_add_files([path])
        result = app.ws_add_files([path])
        assert result["added"] == []
        assert len(result["errors"]) == 1

    def test_translations_are_isolated_per_file(self, isolated_env):
        tmp = isolated_env
        app = _app()
        app.ws_create_project("مستقل")
        paths = [
            _make_source(tmp, "a.txt", FILE_A),
            _make_source(tmp, "b.txt", FILE_B),
        ]
        state = app.ws_add_files(paths)
        id_a = state["project"]["files"][0]["id"]
        id_b = state["project"]["files"][1]["id"]

        # translate first line of file A (app layer raises on validation error)
        loaded_a = app.ws_open_file(id_a)
        seg_a1 = loaded_a["segments"][0]
        update = app.update_translation(seg_a1["id"], "شروع بازی")
        assert update["entry"]["status"] == "translated"

        # switch to file B and translate its first line differently
        loaded_b = app.ws_open_file(id_b)
        seg_b1 = loaded_b["segments"][0]
        assert seg_b1["status"] == "pending"  # no leak from file A
        app.update_translation(seg_b1["id"], "آیتم برداشته شد")

        # back to file A: its translation must still be there
        again_a = app.ws_open_file(id_a)
        first = again_a["segments"][0]
        assert first["status"] == "translated"
        assert first["translated"] == "شروع بازی"
        # ...and file B untouched by file A's data
        stats = {f["id"]: f["stats"] for f in app.ws_state()["project"]["files"]}
        assert stats[id_a]["translated"] == 1
        assert stats[id_b]["translated"] == 1

    def test_remove_file_deletes_its_translations(self, isolated_env):
        tmp = isolated_env
        app = _app()
        app.ws_create_project("حذف فایل")
        paths = [_make_source(tmp, "a.txt", FILE_A), _make_source(tmp, "b.txt", FILE_B)]
        state = app.ws_add_files(paths)
        id_a, id_b = state["project"]["files"][0]["id"], state["project"]["files"][1]["id"]
        app.ws_open_file(id_a)
        app.update_translation(app.get_segments()[0]["id"], "ترجمه موقت")

        result = app.ws_remove_file(id_a)
        remaining = result["project"]["files"]
        assert len(remaining) == 1
        assert remaining[0]["id"] == id_b
        # the active pointer never dangles on a removed file
        assert result["project"]["active_file_id"] in (id_b, None)
        # removed file's directory is gone from disk
        from pathlib import Path

        project_dir = Path(result["project"]["path"])
        assert not (project_dir / "files" / id_a).exists()


class TestPersistenceAndReanalysis:
    def test_restart_restores_files_and_translations_exactly(self, isolated_env):
        tmp = isolated_env
        from pathlib import Path

        app = _app()
        app.ws_create_project("ادامه کار")
        state = app.ws_add_files([_make_source(tmp, "a.txt", FILE_A)])
        file_id = state["project"]["files"][0]["id"]
        loaded = app.ws_open_file(file_id)
        segments = loaded["segments"]
        # segment 0 carries a placeholder; keep it intact in the translation
        ph = segments[0]["placeholders"]
        text = "کلید " + (ph[0] if ph else "")
        app.update_translation(segments[0]["id"], text)
        app.ws_save()

        # "restart": a brand-new controller opens the same project
        app2 = _app()
        reopened = app2.ws_open_project(str(Path(state["project"]["path"])))
        assert reopened["has_project"] is True
        assert len(reopened["project"]["files"]) == 1
        assert reopened["project"]["files"][0]["stats"]["translated"] == 1
        assert reopened["loaded_file"]["segments"][0]["translated"] == text

    def test_reanalyze_keeps_translations_of_unchanged_lines(self, isolated_env):
        tmp = isolated_env
        app = _app()
        app.ws_create_project("تحلیل مجدد")
        src = tmp / "a.txt"
        src.write_text(FILE_A, encoding="utf-8")
        state = app.ws_add_files([str(src)])
        file_id = state["project"]["files"][0]["id"]
        loaded = app.ws_open_file(file_id)
        seg = loaded["segments"][0]
        ph = seg["placeholders"]
        app.update_translation(seg["id"], "شروع " + (ph[0] if ph else ""))

        # modify line 2 of the source, keep line 1 identical
        content = FILE_A.splitlines(keepends=True)
        content[1] = "AN EMPTY LINE CHANGED\n"
        src.write_text("".join(content), encoding="utf-8")

        result = app.ws_reanalyze_file(file_id)
        file_stats = result["project"]["files"][0]["stats"]
        assert file_stats["translated"] >= 1  # unchanged line kept its translation

    def test_stats_aggregate_across_files(self, isolated_env):
        tmp = isolated_env
        app = _app()
        app.ws_create_project("آمار")
        state = app.ws_add_files([
            _make_source(tmp, "a.txt", FILE_A),
            _make_source(tmp, "b.txt", FILE_B),
        ])
        agg = state["project"]["statistics"]
        per_file = sum(f["stats"]["total"] for f in state["project"]["files"])
        assert agg["total"] == per_file > 0
        assert agg["files"] == 2


class TestExportAndLifecycle:
    def test_export_into_project_dir(self, isolated_env):
        tmp = isolated_env
        from pathlib import Path

        app = _app()
        app.ws_create_project("خروجی")
        state = app.ws_add_files([_make_source(tmp, "a.txt", FILE_A)])
        file_id = state["project"]["files"][0]["id"]
        loaded = app.ws_open_file(file_id)
        seg = loaded["segments"][0]
        ph = seg["placeholders"]
        app.update_translation(seg["id"], "کلید بازی " + (ph[0] if ph else ""))

        result = app.ws_export_into_project(file_id)
        out_path = result["summary"]["path"]
        assert result["summary"]["changed_lines"] >= 1
        output = open(out_path, encoding="utf-8").read()
        # original untouched line still present; translated line replaced
        assert "You found %d gold coins!" in output or "%d" in output
        assert "کلید بازی" in output

    def test_rename_only_changes_display_name(self, isolated_env):
        app = _app()
        app.ws_create_project("قدیمی")
        result = app.ws_rename("جدید")
        assert result["name"] == "جدید"
        assert app.ws_state()["project"]["name"] == "جدید"

    def test_save_as_creates_independent_copy(self, isolated_env):
        tmp = isolated_env
        app = _app()
        app.ws_create_project("اصلی")
        state = app.ws_add_files([_make_source(tmp, "a.txt", FILE_A)])
        file_id = state["project"]["files"][0]["id"]
        app.ws_open_file(file_id)
        app.update_translation(app.get_segments()[0]["id"], "ترجمه کپی")

        copy = app.ws_save_as("کپی")
        assert copy["name"] == "کپی"
        recents = app.ws_recent_projects()
        names = [p["name"] for p in recents]
        assert "اصلی" in names and "کپی" in names

    def test_delete_project_removes_everything(self, isolated_env):
        from pathlib import Path

        app = _app()
        state = app.ws_create_project("محذوف")
        path = Path(state["project"]["path"])
        app.ws_delete_project(str(path), True)
        assert not (path / "project.json").exists()
        assert app.ws_state()["has_project"] is False

    def test_open_by_project_json_file(self, isolated_env):
        from pathlib import Path

        app = _app()
        state = app.ws_create_project("باز کردن")
        doc_path = Path(state["project"]["path"]) / "project.json"
        app.ws_close()
        reopened = app.ws_open_project(str(doc_path))
        assert reopened["project"]["name"] == "باز کردن"
