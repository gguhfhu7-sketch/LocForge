"""Validates that a translation preserved every protected placeholder.

Two levels:

1. ``validate_tokens`` — do all sentinel tokens survive the round trip?
   (Works on the protected text before restoration.)
2. ``validate_restored`` — does the restored translation contain exactly
   the same placeholder multiset as the original line? This catches models
   that *invent* extra placeholders or garble one while keeping the count.
"""

from collections import Counter

from core.formats.protection.placeholder_registry import (
    TOKEN_REGEX,
    TOKEN_TEMPLATE,
)


class PlaceholderValidator:

    def validate_tokens(self, original_text: str, translated_text: str, placeholders):
        """Check sentinel tokens of *placeholders* inside *translated_text*.

        Returns {"valid": bool, "errors": [str], "missing": [token], "extra": [token]}
        """
        errors = []
        missing = []
        expected_tokens = [
            TOKEN_TEMPLATE.format(index=i) for i in range(len(placeholders))
        ]
        present = set(TOKEN_REGEX.findall(translated_text or ""))
        expected_indices = {str(i) for i in range(len(placeholders))}

        for index in sorted(expected_indices, key=int):
            token = TOKEN_TEMPLATE.format(index=int(index))
            if token not in (translated_text or ""):
                missing.append(token)
                errors.append(
                    f"توکن Placeholder از دست رفت: {token}"
                )

        extra = [t for t in present if t not in expected_indices]
        for token in extra:
            errors.append(f"توکن ناشناخته در ترجمه: __LF_PH_{token}__")

        return {
            "valid": not errors,
            "errors": errors,
            "missing": missing,
            "extra": [f"__LF_PH_{t}__" for t in extra],
        }

    def validate_restored(self, original_text: str, restored_text: str):
        """Compare placeholder multisets between the original and restored text."""
        from core.formats.protection.placeholder_detector import PlaceholderDetector

        original_set = Counter(PlaceholderDetector().detect(original_text))
        restored_set = Counter(PlaceholderDetector().detect(restored_text or ""))

        errors = []
        for placeholder, count in original_set.items():
            if restored_set.get(placeholder, 0) != count:
                errors.append(
                    f"Placeholder '{placeholder}' در ترجمه {restored_set.get(placeholder, 0)} بار آمده "
                    f"اما {count} بار موردنیاز است."
                )
        for placeholder, count in restored_set.items():
            if placeholder not in original_set:
                errors.append(f"Placeholder اضافی در ترجمه: '{placeholder}'")

        return {
            "valid": not errors,
            "errors": errors,
            "original_placeholders": dict(original_set),
            "restored_placeholders": dict(restored_set),
        }
