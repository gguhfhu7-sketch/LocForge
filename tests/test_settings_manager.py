"""SettingsManager tests — defaults, validation, persistence, recents."""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture
def isolated_env(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCFORGE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("LOCFORGE_SETTINGS", str(tmp_path / "data" / "settings.json"))
    return tmp_path


def _settings():
    from core.settings.settings_manager import SettingsManager

    return SettingsManager()


class TestBasics:
    def test_defaults(self, isolated_env):
        s = _settings()
        assert s.get("provider") == "openai"
        assert s.get("batch_size") == 40  # spec requirement
        assert s.get("auto_save_project") is True
        assert s.get("continue_last_project") is True

    def test_unknown_key_rejected(self, isolated_env):
        s = _settings()
        from core.utils.exceptions import SettingsError

        with pytest.raises(SettingsError):
            s.set("not_a_key", 1)

    def test_set_get_save_load_roundtrip(self, isolated_env):
        s = _settings()
        s.set("preview_line_limit", 250)
        s.set("model", "gpt-4o")
        s.save()

        fresh = _settings()
        assert fresh.get("preview_line_limit") == 250
        assert fresh.get("model") == "gpt-4o"

    def test_user_file_overrides_shipped_defaults_only(self, isolated_env):
        from core.utils import paths as paths_mod

        user_file = paths_mod.user_settings_path()
        user_file.parent.mkdir(parents=True, exist_ok=True)
        user_file.write_text(json.dumps({"timeout": 99, "bogus_key": "x"}), encoding="utf-8")
        s = _settings()
        assert s.get("timeout") == 99
        assert "bogus_key" not in s.as_dict()  # unknown keys are dropped

    def test_corrupt_user_file_falls_back_to_defaults(self, isolated_env):
        from core.utils import paths as paths_mod

        user_file = paths_mod.user_settings_path()
        user_file.parent.mkdir(parents=True, exist_ok=True)
        user_file.write_text("///not json///", encoding="utf-8")
        s = _settings()
        assert s.get("timeout") == 60


class TestRecents:
    def test_recent_projects_capped_at_ten(self, isolated_env):
        s = _settings()
        for i in range(14):
            s.add_recent_project(f"C:/p{i}.json", f"p{i}")
        recents = s.get("recent_projects")
        assert len(recents) == 10
        assert recents[0]["name"] == "p13"  # newest first

    def test_remove_recent_project(self, isolated_env):
        s = _settings()
        s.add_recent_project("C:/a.json", "A")
        s.add_recent_project("C:/b.json", "B")
        s.remove_recent_project("C:/a.json")
        names = [p["name"] for p in s.get("recent_projects")]
        assert names == ["B"]


class TestProviderConfig:
    def test_provider_config_sanitized(self, isolated_env):
        s = _settings()
        s.set("temperature", 5.0)  # out of range on purpose
        cfg = s.get_provider_config()
        assert 0 <= cfg.temperature <= 2  # sanitize clamps into valid range
        assert cfg.provider == "openai"

    def test_batch_size_kept_when_valid(self, isolated_env):
        s = _settings()
        s.set("batch_size", 25)
        assert s.get_provider_config().batch_size == 25
