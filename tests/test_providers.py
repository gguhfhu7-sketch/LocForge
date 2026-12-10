"""Unit tests: provider error mapping (مدیریت خطاهای API) + key storage."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# LF-BUG-016 (portable HTTP stack): the openai SDK >= 2.x depends on
# ``httpx2`` while older versions use ``httpx`` — import whichever the
# installed SDK actually ships instead of hardcoding one of them.
try:  # pragma: no cover - depends on the installed SDK
    import httpx2 as httpx  # noqa: N811
except ImportError:  # pragma: no cover
    import httpx  # noqa: N811

from core.providers.openai_client import OpenAIProvider
from core.providers.provider_config import ProviderConfig
from core.providers.provider_manager import ProviderManager
from core.utils.exceptions import (
    ProviderCancelledError,
    ProviderError,
    ProviderNotConfiguredError,
)


class TestErrorMapping:
    def _provider(self):
        return OpenAIProvider(api_key="ordinary fixture value", config=ProviderConfig())

    def test_no_key_raises_clear_error(self):
        provider = OpenAIProvider(api_key="", config=ProviderConfig())
        with pytest.raises(ProviderNotConfiguredError):
            provider.translate(["x"], system_prompt="p", model="m")

    def test_wrap_authentication(self):
        from openai import AuthenticationError

        error = AuthenticationError(
            "bad key", response=httpx.Response(401, request=httpx.Request("POST", "http://x")),
            body=None,
        )
        wrapped = OpenAIProvider._wrap_error(error)
        assert "کلید" in wrapped.message_fa or "احراز" in wrapped.message_fa

    def test_wrap_rate_limit_is_transient_message(self):
        from openai import RateLimitError

        error = RateLimitError(
            "429", response=httpx.Response(429, request=httpx.Request("POST", "http://x")),
            body=None,
        )
        wrapped = OpenAIProvider._wrap_error(error)
        assert "429" in wrapped.message_fa
        assert RetryManagerCheck.is_transient_message(wrapped.message_fa)

    def test_wrap_timeout(self):
        from openai import APITimeoutError

        request = httpx.Request("POST", "http://x")
        error = APITimeoutError(request=request)
        wrapped = OpenAIProvider._wrap_error(error)
        assert "زمان انتظار" in wrapped.message_fa

    def test_wrap_connection(self):
        from openai import APIConnectionError

        error = APIConnectionError(request=httpx.Request("POST", "http://x"))
        wrapped = OpenAIProvider._wrap_error(error)
        assert "ارتباط" in wrapped.message_fa

    def test_wrap_not_found(self):
        from openai import NotFoundError

        error = NotFoundError(
            "404", response=httpx.Response(404, request=httpx.Request("POST", "http://x")),
            body=None,
        )
        wrapped = OpenAIProvider._wrap_error(error)
        assert "404" in wrapped.message_fa


class RetryManagerCheck:
    @staticmethod
    def is_transient_message(message: str) -> bool:
        from core.batch.retry_manager import RetryManager

        return RetryManager.is_transient(message)


class TestCancellation:
    def test_cancel_check_raises_before_call(self):
        provider = OpenAIProvider(api_key="ordinary fixture value", config=ProviderConfig())
        with pytest.raises(ProviderCancelledError):
            provider.translate(
                ["x"], system_prompt="p", model="m", cancel_check=lambda: True
            )


class TestKeyStorage:
    """keyring errors must never crash and must fall back to memory."""

    def test_manager_rejects_empty_key(self):
        manager = ProviderManager(ProviderConfig())
        result = manager.set_api_key("openai", "  ")
        assert result["ok"] is False

    def test_memory_fallback_when_keyring_fails(self, monkeypatch):
        import keyring

        def boom(*args, **kwargs):
            raise RuntimeError("no backend")

        monkeypatch.setattr(keyring, "set_password", boom)
        monkeypatch.setattr(keyring, "get_password", boom)

        manager = ProviderManager(ProviderConfig())
        result = manager.set_api_key("openai", "ordinary fixture value")
        assert result["ok"] is True
        assert result.get("memory_only") is True
        # retrievable within the session
        assert manager.get_api_key("openai") == "ordinary fixture value"
        assert manager.has_api_key("openai") is True

    def test_key_not_in_logs(self, caplog):
        from core.utils.logger import get_logger

        manager = ProviderManager(ProviderConfig())
        manager.set_api_key("openai", "ordinary fixture value")
        logs = caplog.text + str(os.sys.modules)
        assert "ordinary fixture value" not in caplog.text

    def test_unsupported_provider_raises(self):
        manager = ProviderManager(ProviderConfig())
        with pytest.raises(ProviderNotConfiguredError):
            manager.get_provider("does-not-exist")

    def test_supported_providers_listed(self):
        manager = ProviderManager(ProviderConfig())
        providers = manager.supported_providers()
        names = [p["name"] for p in providers]
        assert "openai" in names


class TestApiKeyPreview:
    """The masked preview shown in the UI must never leak the full key."""

    def test_empty_key_gives_empty_preview(self, monkeypatch):
        import keyring

        monkeypatch.setattr(keyring, "get_password", lambda *a: None)
        manager = ProviderManager(ProviderConfig())
        assert manager.api_key_preview("openai") == ""

    def test_long_key_masked_first4_last4(self, monkeypatch):
        import keyring

        secret = "ordinary fixture value"
        monkeypatch.setattr(keyring, "get_password", lambda *a: secret)
        manager = ProviderManager(ProviderConfig())
        preview = manager.api_key_preview("openai")
        assert preview == "ordi…alue"  # first4 + … + last4
        assert secret not in preview
        assert len(preview) <= 10

    def test_short_key_only_last2(self, monkeypatch):
        import keyring

        monkeypatch.setattr(keyring, "get_password", lambda *a: "abc123")
        manager = ProviderManager(ProviderConfig())
        preview = manager.api_key_preview("openai")
        assert preview == "…23"
        assert "abc123" not in preview

    def test_full_key_never_returned(self, monkeypatch):
        import keyring

        secret = "ordinary fixture value"
        monkeypatch.setattr(keyring, "get_password", lambda *a: secret)
        manager = ProviderManager(ProviderConfig())
        preview = manager.api_key_preview("openai")
        assert secret not in preview
        assert "…" in preview

    def test_provider_status_includes_key_preview(self, monkeypatch):
        """provider_status() must expose key_preview for the UI badge."""
        import keyring

        secret = "ordinary fixture value"
        monkeypatch.setattr(keyring, "get_password", lambda *a: secret)

        from types import SimpleNamespace

        from core.application import ApplicationController

        stub = SimpleNamespace(
            provider_manager=ProviderManager(ProviderConfig()),
            settings={"provider": "openai", "model": "gpt-4o-mini", "base_url": "",
                      "batch_size": 40, "max_retries": 2, "temperature": 0.3,
                      "timeout": 60},
            translator=SimpleNamespace(get_system_prompt=lambda: ""),
        )
        status = ApplicationController.provider_status(stub)
        assert status["key_preview"]["openai"] == "ordi…alue"
        assert status["has_key"]["openai"] is True
        assert secret not in str(status)


class TestProviderConfig:
    def test_sanitize_clamps(self):
        config = ProviderConfig(batch_size=0, timeout=-5, max_retries=99, temperature=10)
        config.sanitize()
        assert config.batch_size == 1
        assert config.timeout == 5
        assert config.max_retries == 8
        assert config.temperature == 2.0

    def test_roundtrip_dict(self):
        config = ProviderConfig(model="test-model", batch_size=25)
        restored = ProviderConfig.from_dict(config.to_dict())
        assert restored.model == "test-model"
        assert restored.batch_size == 25
