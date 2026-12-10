"""Provider registry + secure API key storage.

API keys are stored with ``keyring`` (Windows Credential Manager on the
target platform). If keyring is unavailable (some headless Linux setups),
the key is kept **in memory only** for the session and the UI is told —
keys are never written to JSON files, source code or logs.
"""

import re

import keyring
import keyring.errors

from core.providers.openai_client import OpenAIProvider
from core.providers.provider_config import ProviderConfig
from core.utils.logger import get_logger

logger = get_logger("locforge.providers")

KEYRING_SERVICE = "LocForge"
KEYRING_USER_TEMPLATE = "apikey:{provider}"

# Invisible Unicode characters that sneak into pasted keys (especially when
# copying from web pages inside RTL text) and silently break authentication.
_INVISIBLE_CHARS = (
    "\u200b",  # zero-width space
    "\u200c",  # zero-width non-joiner (ZWNJ — common in Persian text!)
    "\u200d",  # zero-width joiner
    "\u200e",  # left-to-right mark
    "\u200f",  # right-to-left mark
    "\u202a", "\u202b", "\u202c", "\u202d", "\u202e",  # bidi embedding controls
    "\u2066", "\u2067", "\u2068", "\u2069",            # bidi isolate controls
    "\ufeff",  # zero-width no-break space / BOM
)


def sanitize_api_key(api_key: str) -> str:
    """Make a pasted key actually usable: drop invisible Unicode, whitespace,
    surrounding quotes and a leading ``Bearer `` prefix. Server sees exactly
    what the provider issued — the #1 silent cause of 401 errors."""
    if not api_key:
        return ""
    for char in _INVISIBLE_CHARS:
        api_key = api_key.replace(char, "")
    api_key = api_key.strip().strip("'\"«»“”‘’")
    match = re.match(r"^bearer\s+(.+)$", api_key, re.IGNORECASE)
    if match:
        api_key = match.group(1)
    api_key = "".join(api_key.split())       # ALL remaining whitespace removed
    return api_key.strip("'\"«»“”‘’").strip()

# Registry of provider classes; new providers get one line here.
_PROVIDER_CLASSES = {
    OpenAIProvider.name: OpenAIProvider,
}


class ProviderManager:

    def __init__(self, config: ProviderConfig = None):
        self.config = config or ProviderConfig()
        self._keyring_available = True
        self._memory_keys = {}  # fallback when keyring is unavailable
        self._providers = {}

    # ------------------------------------------------------------- keys
    @property
    def keyring_available(self) -> bool:
        return self._keyring_available

    def _check_keyring(self):
        try:
            backend = keyring.get_keyring()
            # Fail early with a probe so we can fall back to memory keys.
            backend.get_password(KEYRING_SERVICE, "__probe__")
            self._keyring_available = True
        except Exception as error:  # noqa: BLE001
            self._keyring_available = False
            logger.warning(f"keyring unavailable ({error}); API keys will be memory-only for this session")

    def set_api_key(self, provider: str, api_key: str) -> dict:
        """Store the key securely. Returns status for the UI.
        The key is sanitized first (invisible Unicode, whitespace, quotes,
        leading 'Bearer ') — the #1 silent cause of 401 errors."""
        provider = provider or self.config.provider
        self._check_keyring()
        if not api_key or not api_key.strip():
            return {"ok": False, "message": "کلید API خالی است."}
        api_key = sanitize_api_key(api_key)
        if not api_key:
            return {
                "ok": False,
                "message": "کلید API خالی است یا فقط از کاراکترهای نامرئی/فاصله تشکیل شده است.",
            }
        user = KEYRING_USER_TEMPLATE.format(provider=provider)
        try:
            keyring.set_password(KEYRING_SERVICE, user, api_key)
            self._providers.clear()  # rebuild clients with the new key
            logger.info(f"API key for provider '{provider}' stored in system keyring.")
            return {
                "ok": True,
                "message": f"کلید API برای {provider} با امنیت ذخیره شد.",
            }
        except keyring.errors.KeyringError as error:
            self._keyring_available = False
            self._memory_keys[provider] = api_key
            self._providers.clear()
            logger.warning(f"keyring set failed ({error}); key kept in memory only")
            return {
                "ok": True,
                "memory_only": True,
                "message": "ذخیره امن سیستم در دسترس نیست؛ کلید فقط تا بستن برنامه در حافظه می‌ماند.",
            }
        except Exception as error:  # noqa: BLE001
            self._memory_keys[provider] = api_key
            self._providers.clear()
            logger.warning(f"keyring unexpected failure ({error}); key kept in memory only")
            return {
                "ok": True,
                "memory_only": True,
                "message": "ذخیره امن سیستم در دسترس نیست؛ کلید فقط تا بستن برنامه در حافظه می‌ماند.",
            }

    def get_api_key(self, provider: str) -> str:
        provider = provider or self.config.provider
        user = KEYRING_USER_TEMPLATE.format(provider=provider)
        try:
            key = keyring.get_password(KEYRING_SERVICE, user)
            if key:
                return key
        except Exception:  # noqa: BLE001
            self._keyring_available = False
        return self._memory_keys.get(provider, "")

    def delete_api_key(self, provider: str) -> dict:
        provider = provider or self.config.provider
        self._memory_keys.pop(provider, None)
        self._providers.clear()  # clients holding the deleted key must go
        user = KEYRING_USER_TEMPLATE.format(provider=provider)
        try:
            keyring.delete_password(KEYRING_SERVICE, user)
            return {"ok": True, "message": "کلید API حذف شد."}
        except keyring.errors.PasswordDeleteError:
            return {"ok": True, "message": "کلید ذخیره‌شده‌ای پیدا نشد (حذف انجام شد)."}
        except Exception as error:  # noqa: BLE001
            return {"ok": False, "message": f"حذف کلید ناموفق بود: {error}"}

    def has_api_key(self, provider: str) -> bool:
        return bool(self.get_api_key(provider))

    def api_key_preview(self, provider: str) -> str:
        """Masked preview (e.g. ``sk-1…9f2a``) so the UI can show *which* key
        is saved without ever exposing the full secret."""
        key = self.get_api_key(provider)
        if not key:
            return ""
        if len(key) <= 8:
            return "…" + key[-2:]
        return key[:4] + "…" + key[-4:]

    # -------------------------------------------------------- providers
    def get_provider(self, provider_name: str = None) -> OpenAIProvider:
        name = provider_name or self.config.provider
        cls = _PROVIDER_CLASSES.get(name)
        if cls is None:
            from core.utils.exceptions import ProviderNotConfiguredError

            raise ProviderNotConfiguredError(
                f"ارائه‌دهنده '{name}' پشتیبانی نمی‌شود.",
                f"Provider '{name}' is not supported.",
            )
        key = self.get_api_key(name) if cls.requires_api_key else ""
        cache_key = (name, key)
        provider = self._providers.get(cache_key)
        if provider is None:
            provider = cls(api_key=key, config=self.config)
            self._providers[cache_key] = provider
        else:
            provider.config = self.config
        return provider

    def supported_providers(self):
        return [
            {
                "name": cls.name,
                "label": cls.label,
                "requires_api_key": cls.requires_api_key,
                "supports_model_listing": cls.supports_model_listing,
            }
            for cls in _PROVIDER_CLASSES.values()
        ]

    def update_config(self, config: ProviderConfig):
        self.config = config.sanitize()
        self._providers.clear()
