"""Format registry — the extension point for future file formats.

The current version ships the TXT handler only. Adding JSON/XML/CSV later
means writing a parser+writer pair with the same interface and registering
it here; FileManager and the bridge pick it up automatically.
"""

from core.formats.txt_parser import TXTParser
from core.formats.txt_writer import TXTWriter


class FormatDetector:

    def __init__(self):
        # extension (lowercase, with dot) → parser class
        self._parsers = {
            ".txt": TXTParser,
        }

    def detect_format(self, file_path) -> str:
        from pathlib import Path

        suffix = Path(file_path).suffix.lower()
        if suffix in self._parsers:
            return suffix.lstrip(".")
        return suffix.lstrip(".")

    def is_supported(self, file_path) -> bool:
        from pathlib import Path

        return Path(file_path).suffix.lower() in self._parsers

    def supported_extensions(self):
        return sorted(self._parsers.keys())

    def get_parser(self, file_path):
        from pathlib import Path

        suffix = Path(file_path).suffix.lower()
        parser_cls = self._parsers.get(suffix)
        if parser_cls is None:
            return None
        return parser_cls()

    def register_format(self, extension: str, parser_cls):
        self._parsers[extension.lower()] = parser_cls
