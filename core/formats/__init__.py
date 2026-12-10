"""File format subsystem: parsers, writers, metadata, encoding."""

from core.formats.encoding_detector import (
    EncodingDetector,
    can_encode,
    decode_bytes,
    detect_encoding,
    encode_text,
    list_supported_encodings,
)
from core.formats.file_metadata import FileMetadata
from core.formats.format_detector import FormatDetector
from core.formats.text_entry import TextEntry
from core.formats.txt_parser import TXTParser
from core.formats.txt_writer import TXTWriter

__all__ = [
    "EncodingDetector",
    "FileMetadata",
    "FormatDetector",
    "TextEntry",
    "TXTParser",
    "TXTWriter",
    "can_encode",
    "decode_bytes",
    "detect_encoding",
    "encode_text",
    "list_supported_encodings",
]
