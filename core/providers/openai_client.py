"""OpenAI provider built on the official ``openai`` SDK.

- No raw HTTP calls; everything goes through ``OpenAI(**client_kwargs)``.
- ``base_url`` is honoured so any OpenAI-compatible service works
  (OpenRouter, LM Studio, Azure-compatible gateways, ...).
- Transient failures raise ProviderError with a message that the retry
  layer recognises (rate limit/timeout/5xx).
- Never logs or returns the API key.
"""

import openai
from openai import OpenAI, APIError, APIConnectionError, APITimeoutError, RateLimitError, AuthenticationError, BadRequestError, PermissionDeniedError, NotFoundError

from core.providers.base_provider import BaseProvider
from core.providers.provider_config import ProviderConfig
from core.utils.exceptions import (
    ProviderCancelledError,
    ProviderError,
    ProviderNotConfiguredError,
)
from core.utils.logger import get_logger

logger = get_logger("locforge.provider.openai")


class OpenAIProvider(BaseProvider):

    name = "openai"
    label = "OpenAI و سرویس‌های سازگار"
    supports_model_listing = True

    def __init__(self, api_key: str = None, config: ProviderConfig = None):
        self.config = config or ProviderConfig()
        self._api_key = api_key or ""
        self._client = None

    def set_api_key(self, api_key: str):
        self._api_key = api_key or ""
        self._client = None  # force rebuild

    def has_key(self) -> bool:
        return bool(self._api_key)

    def _build_client(self) -> OpenAI:
        if not self._api_key:
            raise ProviderNotConfiguredError(
                "کلید API ثبت نشده است؛ ابتدا در بخش سرویس‌های هوش مصنوعی کلید را وارد کن.",
                "API key is not configured.",
            )
        kwargs = {
            "api_key": self._api_key,
            "timeout": self.config.timeout,
            "max_retries": 0,  # retries are handled by RetryManager (visible in UI)
        }
        if self.config.base_url:
            base = self.config.base_url
            if not base.lower().startswith(("http://", "https://")):
                raise ProviderError(
                    f'Base URL نامعتبر است: «{base}» — باید با http:// یا https:// شروع شود '
                    '(مثال درست: https://openrouter.ai/api/v1 یا http://localhost:1234/v1)',
                    f"Invalid base URL: {base} — must start with http:// or https://",
                )
            kwargs["base_url"] = base
        try:
            return OpenAI(**kwargs)
        except Exception as error:  # noqa: BLE001
            raise ProviderError(
                f"ساخت کلاینت OpenAI ناموفق بود: {error}",
                f"Failed to build OpenAI client: {error}",
            ) from error

    def _get_client(self) -> OpenAI:
        if self._client is None:
            self._client = self._build_client()
        return self._client

    def _masked_key(self) -> str:
        """Safe preview of the key in use (sk-p…abcd) for diagnostics."""
        key = self._api_key or ""
        if not key:
            return ""
        if len(key) <= 8:
            return "…" + key[-2:]
        return key[:4] + "…" + key[-4:]

    @staticmethod
    def _endpoint_of(error: Exception) -> str:
        """Best-effort endpoint URL from an SDK error (for diagnostics)."""
        try:
            url = getattr(getattr(error, "response", None), "request", None)
            url = getattr(url, "url", None) or getattr(getattr(error, "request", None), "url", None)
            if url:
                return str(url).split("?")[0]
        except Exception:  # noqa: BLE001
            pass
        return ""

    @staticmethod
    def _wrap_error(error: Exception, key_preview: str = "") -> ProviderError:
        """Map SDK exceptions to localized ProviderError messages."""
        if isinstance(error, AuthenticationError):
            endpoint = OpenAIProvider._endpoint_of(error)
            where = f" — آدرس سرویس: {endpoint}" if endpoint else ""
            key_info = f" — کلید استفاده‌شده: {key_preview}" if key_preview else ""
            return ProviderError(
                "کلید API پذیرفته نشد (خطای احراز هویت 401)" + where + key_info
                + ". چک‌لیست: اگر کلید مال سرویسی جز OpenAI رسمی است (OpenRouter، AvalAI، LM Studio و…)، "
                "حتماً Base URL همان سرویس را در تنظیمات وارد کن؛ کلید را بدون فاصله و بدون «Bearer» کپی کن؛ "
                "اگر کلید OpenAI رسمی است، اعتبار و فعال‌بودنش را در سایت بسنج و اتصال از IP مجاز باشد.",
                "Authentication failed (401).",
            )
        if isinstance(error, RateLimitError):
            return ProviderError(
                "محدودیت نرخ درخواست (429)؛ چند لحظه بعد دوباره تلاش کن.",
                "Rate limit exceeded (429).",
            )
        if isinstance(error, APITimeoutError):
            return ProviderError(
                f"زمان انتظار پاسخ API تمام شد ({getattr(error, 'timeout', '')}s).",
                "API request timed out.",
            )
        if isinstance(error, APIConnectionError):
            endpoint = OpenAIProvider._endpoint_of(error)
            where = f" (آدرس: {endpoint})" if endpoint else ""
            return ProviderError(
                f"ارتباط با سرویس برقرار نشد{where}؛ اینترنت یا آدرس سرویس (Base URL) را بررسی کن.",
                "Connection error talking to the provider.",
            )
        if isinstance(error, NotFoundError):
            return ProviderError(
                "مدل یا آدرس سرویس پیدا نشد (404)؛ نام مدل را بررسی کن.",
                "Model or endpoint not found (404).",
            )
        if isinstance(error, PermissionDeniedError):
            return ProviderError(
                "دسترسی به این مدل مجاز نیست (403).",
                "Permission denied (403).",
            )
        if isinstance(error, BadRequestError):
            return ProviderError(
                f"درخواست نامعتبر (400): {getattr(error, 'message', error)}",
                f"Bad request (400): {getattr(error, 'message', error)}",
            )
        if isinstance(error, APIError):
            return ProviderError(
                f"خطای سرویس هوش مصنوعی: {getattr(error, 'message', error)}",
                f"Provider API error: {error}",
            )
        return ProviderError(str(error), str(error))

    def translate(self, texts, system_prompt: str, model: str, cancel_check=None) -> str:
        """One chat completion for a batch of protected texts."""
        if cancel_check and cancel_check():
            raise ProviderCancelledError("عملیات لغو شد.", "Cancelled.")

        client = self._get_client()
        messages = [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": "\n".join(
                    f"[{index}] {text}" for index, text in enumerate(texts, start=1)
                ),
            },
        ]
        try:
            response = client.chat.completions.create(
                model=model or self.config.model,
                messages=messages,
                temperature=self.config.temperature,
            )
        except ProviderError:
            raise
        except (APIError, APITimeoutError, APIConnectionError) as error:
            raise self._wrap_error(error, self._masked_key()) from error
        except Exception as error:  # noqa: BLE001
            raise self._wrap_error(error, self._masked_key()) from error

        if cancel_check and cancel_check():
            raise ProviderCancelledError("عملیات لغو شد.", "Cancelled.")

        try:
            choice = response.choices[0]
            content = choice.message.content
        except (AttributeError, IndexError) as error:
            raise ProviderError(
                "پاسخ سرویس ساختار غیرمنتظره‌ای داشت.",
                "Unexpected provider response structure.",
            ) from error

        # Truncation guard (audit §7.2): with finish_reason == "length" the
        # provider cut the answer mid-way. Without this check the tail of a
        # large batch silently disappeared (missing [n] items) and looked
        # like random per-line failures. Fail loudly with an actionable
        # message instead.
        finish_reason = getattr(choice, "finish_reason", None)
        if str(finish_reason).lower().endswith("length"):
            raise ProviderError(
                "پاسخ مدل به‌خاطر سقف طول (max_tokens) نیمه‌کاره بریده شد؛ "
                "اندازه بچ را در تنظیمات کمتر کن یا مدل دیگری را امتحان کن و دوباره تلاش کن.",
                "Provider response was truncated (finish_reason=length); reduce batch size or try another model.",
            )

        if content is None:
            raise ProviderError(
                "پاسخ خالی از سرویس دریافت شد.",
                "Empty response from provider.",
            )
        return content

    def test_connection(self, model: str = None) -> dict:
        """Send a tiny request to verify key/model/base_url."""
        try:
            client = self._get_client()
            response = client.chat.completions.create(
                model=model or self.config.model,
                messages=[
                    {"role": "system", "content": "You are a connection test."},
                    {"role": "user", "content": "Reply with exactly: OK"},
                ],
                temperature=0,
            )
            reply = response.choices[0].message.content or ""
            return {"ok": True, "message": "اتصال موفق بود.", "reply": reply.strip()[:80]}
        except ProviderError as error:
            return {"ok": False, "message": error.message_fa}
        except Exception as error:  # noqa: BLE001
            wrapped = self._wrap_error(error, self._masked_key())
            return {"ok": False, "message": wrapped.message_fa}

    def list_models(self) -> list:
        try:
            client = self._get_client()
            models = client.models.list()
            ids = sorted(m.id for m in models.data)
            return ids
        except ProviderError:
            raise
        except Exception as error:  # noqa: BLE001
            raise self._wrap_error(error, self._masked_key()) from error
