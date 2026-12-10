"""Token registry for the protect → translate → restore cycle.

Each placeholder found in a segment is exchanged for a sentinel token:

    __LF_PH_0__, __LF_PH_1__, ...

The token alphabet (letters, digits, underscores between double
underscores) is highly unlikely to be produced by a translation model and
is easy to verify after the round trip.

The registry is intentionally stateless per call: it maps the placeholder
list of ONE segment. Batch protection is handled by the caller creating one
registry per segment.
"""

import re

from core.formats.protection.placeholder_detector import PlaceholderDetector

TOKEN_TEMPLATE = "__LF_PH_{index}__"
TOKEN_REGEX = re.compile(r"__LF_PH_(\d+)__")


class PlaceholderRegistry:

    def __init__(self, detector: PlaceholderDetector = None):
        self.detector = detector or PlaceholderDetector()

    def protect(self, text: str):
        """Replace placeholders with tokens.

        Returns a dict:
        {
            "protected_text": str,
            "placeholders": [original placeholder strings],
            "tokens": [token strings],
        }
        """
        placeholders = self.detector.detect(text)
        protected_text = text
        tokens = []
        for index, placeholder in enumerate(placeholders):
            token = TOKEN_TEMPLATE.format(index=index)
            tokens.append(token)
            # Replace only the first occurrence each time; repeated
            # identical placeholders appear multiple times in the list.
            protected_text = protected_text.replace(placeholder, token, 1)
        return {
            "protected_text": protected_text,
            "placeholders": placeholders,
            "tokens": tokens,
        }

    def restore(self, text: str, placeholders) -> str:
        """Put the original placeholders back into *text*.

        Raises ValueError when a token is missing, so callers never accept a
        translation that silently dropped a placeholder.
        """
        result = text
        for index, placeholder in enumerate(placeholders):
            token = TOKEN_TEMPLATE.format(index=index)
            if token not in result:
                raise ValueError(
                    f"Placeholder token lost during translation: {token} ({placeholder})"
                )
            result = result.replace(token, placeholder)
        return result

    def find_tokens(self, text: str):
        """Return the token indices present in *text*."""
        return [int(m.group(1)) for m in TOKEN_REGEX.finditer(text or "")]

    @staticmethod
    def token(index: int) -> str:
        return TOKEN_TEMPLATE.format(index=index)
