"""Metadata describing the source file precisely enough to reconstruct it."""

from dataclasses import dataclass, field, asdict


@dataclass
class FileMetadata:
    name: str = ""
    size: int = 0
    line_count: int = 0
    encoding: str = "utf-8"
    newline: str = "LF"
    has_final_newline: bool = False
    # Extra information collected by the parser (kept optional for
    # backwards compatibility with older serialized projects).
    path: str = ""
    mixed_newlines: bool = False
    translatable_lines: int = 0
    empty_lines: int = 0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "FileMetadata":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})
