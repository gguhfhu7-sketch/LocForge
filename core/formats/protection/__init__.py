"""Placeholder protection subsystem.

Kept as a package so new protection strategies (e.g. per-game glossaries,
regex packs for specific engines) can be added without touching the rest
of the pipeline.
"""

from core.formats.protection.placeholder_detector import PlaceholderDetector
from core.formats.protection.placeholder_registry import PlaceholderRegistry
from core.formats.protection.placeholder_validator import PlaceholderValidator
from core.formats.protection.protection_rules import find_placeholders, ALL_PATTERNS

__all__ = [
    "PlaceholderDetector",
    "PlaceholderRegistry",
    "PlaceholderValidator",
    "find_placeholders",
    "ALL_PATTERNS",
]
