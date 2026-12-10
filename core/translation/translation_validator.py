"""Translation validation with localized (Persian) error messages.

``validate`` checks a single translation against its segment:

- type/empty checks
- every protected placeholder token must be present (pre-restore check)
- warnings (non-blocking): translation equals the source when the source
  contains Latin letters (suspicious for an EN→FA project)

``validate_batch`` runs the same check for a whole {id: text} mapping and
returns per-segment results so one bad line never aborts a batch.
"""

from core.formats.protection.placeholder_registry import TOKEN_TEMPLATE
import re

_HAS_LATIN = re.compile(r"[A-Za-z]")


class TranslationValidator:

    def validate(self, segment, translated_text):
        """Validate one translation. Returns {"valid", "errors", "warnings"}."""
        errors = []
        warnings = []

        if not isinstance(translated_text, str):
            errors.append("ترجمه باید متن باشد.")
            return {"valid": False, "errors": errors, "warnings": warnings}

        if not translated_text.strip():
            errors.append("ترجمه خالی است.")

        # Newlines inside a single-line segment would corrupt reconstruction.
        if "\n" in translated_text or "\r" in translated_text:
            errors.append("ترجمه یک خط باید بدون شکستگی خط (Enter) باشد.")

        placeholders = segment.get("placeholders", []) if isinstance(segment, dict) else segment.placeholders

        for index in range(len(placeholders)):
            token = TOKEN_TEMPLATE.format(index=index)
            if token not in translated_text:
                errors.append(f"توکن Placeholder '{token}' در ترجمه نیست.")

        original = segment.get("original") if isinstance(segment, dict) else segment.original
        if (
            original
            and translated_text.strip()
            and original.strip() == translated_text.strip()
            and _HAS_LATIN.search(original)
        ):
            warnings.append("ترجمه با متن اصلی یکسان است؛ احتمالاً ترجمه نشده.")

        return {"valid": not errors, "errors": errors, "warnings": warnings}

    def validate_batch(self, segments, translations):
        """Validate {segment_id: translated_text}. Never raises."""
        results = []
        for segment in segments:
            segment_id = segment["id"] if isinstance(segment, dict) else segment.id
            translated_text = translations.get(segment_id)
            if translated_text is None:
                results.append(
                    {
                        "id": segment_id,
                        "valid": False,
                        "errors": ["ترجمه‌ای برای این خط دریافت نشد."],
                        "warnings": [],
                    }
                )
                continue
            result = self.validate(segment, translated_text)
            result["id"] = segment_id
            results.append(result)
        return results
