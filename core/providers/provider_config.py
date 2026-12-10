"""Provider configuration model + defaults."""

from dataclasses import dataclass, field, asdict

# Invisible Unicode (ZWNJ etc. — common in Persian text) breaks URLs silently.
_INVISIBLE_URL_CHARS = (
    "\u200b", "\u200c", "\u200d", "\u200e", "\u200f",
    "\u202a", "\u202b", "\u202c", "\u202d", "\u202e",
    "\u2066", "\u2067", "\u2068", "\u2069", "\ufeff",
)


def sanitize_base_url(base_url: str) -> str:
    """Clean a pasted Base URL: invisible chars, whitespace, quotes and
    trailing slashes are removed so the endpoint is exactly what user meant."""
    if not base_url:
        return ""
    for char in _INVISIBLE_URL_CHARS:
        base_url = base_url.replace(char, "")
    base_url = "".join(base_url.split())
    base_url = base_url.strip("'\"«»“”‘’")
    return base_url.rstrip("/")


@dataclass
class ProviderConfig:
    provider: str = "openai"
    model: str = "gpt-4o-mini"
    base_url: str = ""          # empty → provider default; enables compatible services
    temperature: float = 0.3
    timeout: int = 60           # seconds per request
    max_retries: int = 2        # API-level transient retries
    batch_size: int = 40        # project default, user configurable
    system_prompt: str = ""     # empty → PromptBuilder default
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "ProviderConfig":
        known = {f for f in cls.__dataclass_fields__}
        cfg = cls(**{k: v for k, v in (data or {}).items() if k in known})
        return cfg

    def sanitize(self):
        """Clamp values into safe ranges (called after loading user data)."""
        self.base_url = sanitize_base_url(self.base_url)
        self.timeout = max(5, min(int(self.timeout if self.timeout else 60), 600))
        self.max_retries = max(0, min(int(self.max_retries if self.max_retries is not None else 2), 8))
        self.batch_size = max(1, min(int(self.batch_size if self.batch_size is not None else 40), 500))
        self.temperature = max(0.0, min(float(self.temperature if self.temperature is not None else 0.3), 2.0))
        return self
