"""Provider abstraction.

A provider wraps one AI service behind a tiny interface so the rest of the
application never imports vendor SDKs directly. Future providers (Google,
Anthropic, local models) implement the same two methods.
"""


class BaseProvider:
    """Contract for every AI provider."""

    name = "base"
    label = "پایه"
    requires_api_key = True
    supports_model_listing = False

    def translate(self, texts, system_prompt: str, model: str, cancel_check=None) -> str:
        """Translate *texts* (protected strings) → raw model response text."""
        raise NotImplementedError

    def test_connection(self, model: str) -> dict:
        """Cheap call to verify key/model. Returns {"ok", "message", "reply"}."""
        raise NotImplementedError

    def list_models(self) -> list:
        """Return available models when supported ([] otherwise)."""
        return []
