"""Application settings.

Two layers:
- ``config/default_settings.json`` — shipped defaults (repo).
- ``<data>/settings.json`` — user overrides (auto-created on first save).

Everything except API keys lives here; keys go to the system keyring.
"""

import json
import threading
from pathlib import Path

from core.providers.provider_config import ProviderConfig
from core.utils.exceptions import SettingsError
from core.utils.logger import get_logger
from core.utils.paths import default_settings_path, user_settings_path

logger = get_logger("locforge.settings")

FILE_LOCK = threading.Lock()

SETTING_KEYS = {
    "batch_size",
    "system_prompt",
    "provider",
    "model",
    "base_url",
    "temperature",
    "timeout",
    "max_retries",
    "auto_save_project",
    "preview_line_limit",
    "recent_projects",
    "window_geometry",
    "manual_encoding",
    "projects_root",
    "continue_last_project",
}


class SettingsManager:

    DEFAULTS = {
        "provider": "openai",
        "model": "gpt-4o-mini",
        "base_url": "",
        "temperature": 0.3,
        "timeout": 60,
        "max_retries": 2,
        "batch_size": 40,  # project requirement: default stays 40
        "system_prompt": "",
        "auto_save_project": True,
        "preview_line_limit": 100,
        "recent_projects": [],
        "window_geometry": None,
        "manual_encoding": "auto",
        "projects_root": "",       # empty → <data>/Projects
        "continue_last_project": True,
    }

    def __init__(self):
        self._settings = dict(self.DEFAULTS)
        self.load()

    # ------------------------------------------------------------ io
    def load(self):
        merged = dict(self.DEFAULTS)
        merged.update(self._read_json(default_settings_path()))
        user_path = user_settings_path()
        if user_path.exists():
            merged.update(self._read_json(user_path))
        # Only accept known keys (guards against corrupt/hand-edited files).
        self._settings = {k: v for k, v in merged.items() if k in SETTING_KEYS}
        if not isinstance(self._settings.get("recent_projects"), list):
            self._settings["recent_projects"] = []
        return self._settings

    def save(self):
        path = user_settings_path()
        try:
            with FILE_LOCK:
                path.parent.mkdir(parents=True, exist_ok=True)
                # Atomic write (audit §7.3): a crash mid-save must never
                # leave a half-written settings.json behind (which reset
                # every setting to defaults). tmp + replace, like the
                # workspace store does for translations.json.
                tmp = path.with_suffix(".json.tmp")
                tmp.write_text(
                    json.dumps(self._settings, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                tmp.replace(path)
        except OSError as error:
            raise SettingsError(
                f"ذخیره تنظیمات ناموفق بود: {error}", f"Failed to save settings: {error}"
            ) from error
        logger.info("Settings saved.")
        return self._settings

    @staticmethod
    def _read_json(path):
        path = Path(path)
        if not path.exists():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as error:
            logger.warning(f"Settings file unreadable ({path}): {error}")
            return {}

    # ------------------------------------------------------- accessors
    def get(self, key, default=None):
        return self._settings.get(key, self.DEFAULTS.get(key, default))

    def set(self, key, value):
        if key not in SETTING_KEYS:
            raise SettingsError(f"تنظیم نامعتبر: {key}", f"Unknown setting: {key}")
        self._settings[key] = value

    def as_dict(self, redact=False):
        return dict(self._settings)

    def get_provider_config(self) -> ProviderConfig:
        return ProviderConfig(
            provider=self.get("provider"),
            model=self.get("model"),
            base_url=self.get("base_url"),
            temperature=self.get("temperature"),
            timeout=self.get("timeout"),
            max_retries=self.get("max_retries"),
            batch_size=self.get("batch_size"),
            system_prompt=self.get("system_prompt"),
        ).sanitize()

    def add_recent_project(self, path, name, progress=""):
        entries = [p for p in self._settings["recent_projects"] if p.get("path") != path]
        entries.insert(0, {"path": path, "name": name, "progress": progress})
        self._settings["recent_projects"] = entries[:10]
        self.save()

    def remove_recent_project(self, path):
        self._settings["recent_projects"] = [
            p for p in self._settings["recent_projects"] if p.get("path") != path
        ]
        self.save()
