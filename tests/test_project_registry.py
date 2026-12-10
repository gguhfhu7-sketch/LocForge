"""ProjectRegistry tests — persistent index behind the start page."""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture
def isolated_env(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCFORGE_DATA_DIR", str(tmp_path / "data"))
    return tmp_path


def _registry():
    from core.project.project_registry import ProjectRegistry

    return ProjectRegistry()


class TestEntries:
    def test_add_and_dedupe(self, isolated_env, tmp_path):
        reg = _registry()
        path = str(tmp_path / "p1.json")
        entry = reg.add_or_update(path, name="پروژه یک")
        assert entry["name"] == "پروژه یک"
        assert reg.count() == 1

        second = reg.add_or_update(path, name="نام تازه")
        assert reg.count() == 1  # same path → updated, not duplicated
        assert second["name"] == "نام تازه"
        assert reg.entries()[0]["path"] == str(tmp_path / "p1.json")

    def test_newest_first_ordering(self, isolated_env, tmp_path):
        reg = _registry()
        reg.add_or_update(str(tmp_path / "a.json"), name="A")
        reg.add_or_update(str(tmp_path / "b.json"), name="B")
        reg.add_or_update(str(tmp_path / "a.json"), name="A updated")  # touch A
        names = [e["name"] for e in reg.entries(check_files=False)]
        assert names == ["A updated", "B"]

    def test_missing_file_flagged(self, isolated_env, tmp_path):
        reg = _registry()
        reg.add_or_update(str(tmp_path / "gone.json"), name="G")
        # file never created → exists False
        assert reg.entries()[0]["exists"] is False
        assert reg.entries(check_files=False)[0]["exists"] is True

    def test_remove_with_delete_file(self, isolated_env, tmp_path):
        reg = _registry()
        path = tmp_path / "p.json"
        path.write_text("{}", encoding="utf-8")
        reg.add_or_update(str(path), name="X")
        reg.remove(str(path), delete_file=True)
        assert reg.count() == 0
        assert not path.exists()

    def test_rename_path_moves_entry(self, isolated_env, tmp_path):
        reg = _registry()
        old = str(tmp_path / "old.json")
        new = str(tmp_path / "new.json")
        reg.add_or_update(old, name="قدیمی")
        reg.rename_path(old, new, new_name="جدید")
        assert reg.get(new)["name"] == "جدید"
        assert reg.get(old) is None

    def test_most_recent_prefers_last_opened(self, isolated_env, tmp_path):
        reg = _registry()
        a = tmp_path / "a.json"
        a.write_text("{}", encoding="utf-8")
        b = tmp_path / "b.json"
        b.write_text("{}", encoding="utf-8")
        reg.add_or_update(str(a), name="A")
        reg.add_or_update(str(b), name="B", opened=True)
        assert reg.most_recent()["name"] == "B"

    def test_corrupt_registry_recovers(self, isolated_env, tmp_path):
        from core.utils import paths as paths_mod

        registry_file = paths_mod.projects_registry_path()
        registry_file.write_text("{ broken json !!!", encoding="utf-8")
        reg = _registry()  # must not raise
        assert reg.count() == 0
        reg.add_or_update(str(tmp_path / "x.json"), name="X")
        # and a healthy save follows
        assert json.loads(registry_file.read_text(encoding="utf-8"))["projects"]

    def test_persistence_across_instances(self, isolated_env, tmp_path):
        reg = _registry()
        reg.add_or_update(str(tmp_path / "p.json"), name="ماندگار")
        again = _registry()
        assert again.get(str(tmp_path / "p.json"))["name"] == "ماندگار"
