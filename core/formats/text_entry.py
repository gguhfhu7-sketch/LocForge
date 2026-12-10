"""One translatable unit extracted from a source file.

A ``TextEntry`` keeps everything needed to put the translated text back into
the original file byte-for-byte structure:

- ``line_number``: 1-based position in the original file.
- ``original``: the visible text of the line (line ending removed).
- ``indent`` / ``trailing``: leading/trailing whitespace of the original
  line. The analyzer strips them before translation and the writer puts
  them back, so game-script indentation survives the round trip.
- ``newline``: the exact line ending used by this line (files may mix
  CRLF and LF; the original ending is always restored).
- ``placeholders``: every protected token found in this line.
"""

from dataclasses import dataclass, field, asdict

LINE_ENDINGS = {
    "CRLF": "\r\n",
    "LF": "\n",
    "CR": "\r",
}


@dataclass
class TextEntry:
    id: int
    line_number: int
    original: str
    indent: str = ""
    trailing: str = ""
    newline: str = "LF"
    placeholders: list = field(default_factory=list)
    translated: str = ""
    status: str = "pending"  # pending | translated | failed
    error: str = ""
    is_duplicate: bool = False
    duplicate_of: int = 0
    chars: int = 0

    def raw_original(self) -> str:
        """Original line including indent/trailing whitespace."""
        return f"{self.indent}{self.original}{self.trailing}"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "TextEntry":
        known = {f for f in cls.__dataclass_fields__}
        entry = cls(**{k: v for k, v in data.items() if k in known})
        return entry
