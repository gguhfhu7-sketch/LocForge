"""Placeholder protector — the per-segment protect/restore facade.

This module is the translation layer's entry point into the protection
subsystem. It keeps the original project's API (``protect``/``restore``)
while delegating to :class:`PlaceholderRegistry`, which now covers the full
pattern set ({VAR}, %s/%d/%03d/%%, ${VAR}, {{var}}, <tags>).
"""

from core.formats.protection.placeholder_detector import PlaceholderDetector
from core.formats.protection.placeholder_registry import PlaceholderRegistry
from core.formats.protection.placeholder_validator import PlaceholderValidator

# Token used by v1 of the project; kept so old serialized segments still work.
LEGACY_TOKEN_TEMPLATE = "__LF_PLACEHOLDER_{index}__"


class PlaceholderProtector:

    def __init__(self):
        self.registry = PlaceholderRegistry(PlaceholderDetector())
        self.validator = PlaceholderValidator()

    def protect(self, text: str):
        """Replace every placeholder with a sentinel token.

        Returns {"protected_text", "placeholders", "tokens"}.
        """
        return self.registry.protect(text)

    def restore(self, translated_text: str, placeholders) -> str:
        """Restore original placeholders; raises if a token was lost."""
        return self.registry.restore(translated_text, placeholders)

    def validate_protected(self, original_text: str, translated_text: str, placeholders):
        """Validate that every token survived translation (pre-restore)."""
        return self.validator.validate_tokens(original_text, translated_text, placeholders)

    def validate_restored(self, original_text: str, restored_text: str):
        """Validate placeholder multiset after restoration."""
        return self.validator.validate_restored(original_text, restored_text)

    def restore_legacy(self, translated_text: str, placeholders) -> str:
        """Restore v1 tokens (__LF_PLACEHOLDER_N__) — for old project files."""
        for index, placeholder in enumerate(placeholders):
            token = LEGACY_TOKEN_TEMPLATE.format(index=index)
            if token not in translated_text:
                raise ValueError(f"Placeholder was lost during translation: {token}")
            translated_text = translated_text.replace(token, placeholder)
        return translated_text
