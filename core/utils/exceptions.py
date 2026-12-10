"""LocForge exception hierarchy.

All custom exceptions derive from LocForgeError so the bridge and the UI can
distinguish application errors from unexpected Python errors.
"""


class LocForgeError(Exception):
    """Base class for every LocForge specific error."""

    def __init__(self, message_fa, message_en="", details=None):
        super().__init__(message_en or message_fa)
        self.message_fa = message_fa
        self.message_en = message_en or message_fa
        self.details = details or {}


class FileLoadError(LocForgeError):
    """Raised when a file cannot be read or decoded."""


class EncodingError(FileLoadError):
    """Raised when encoding detection/encoding text fails."""


class AnalysisError(LocForgeError):
    """Raised when text analysis fails."""


class TranslationError(LocForgeError):
    """Raised when a translation operation fails."""


class PlaceholderError(TranslationError):
    """Raised when placeholders are lost or corrupted."""


class ValidationError(TranslationError):
    """Raised when translation validation fails."""


class ExportError(LocForgeError):
    """Raised when file reconstruction/export fails."""


class ProviderError(LocForgeError):
    """Raised when an AI provider call fails."""


class ProviderNotConfiguredError(ProviderError):
    """Raised when a provider is used without a key/model."""


class ProviderCancelledError(ProviderError):
    """Raised when the user cancels an in-flight provider operation."""


class ProjectError(LocForgeError):
    """Raised when project save/load fails."""


class SettingsError(LocForgeError):
    """Raised when settings load/save fails."""
