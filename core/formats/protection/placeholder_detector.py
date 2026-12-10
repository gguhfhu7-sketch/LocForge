"""Finds placeholders inside a text line using protection_rules patterns."""

from core.formats.protection import protection_rules


class PlaceholderDetector:

    def detect(self, text: str):
        """Return the ordered list of placeholders inside *text*."""
        if not text:
            return []
        return protection_rules.find_placeholders(text)

    def count(self, text: str) -> int:
        return len(self.detect(text))
