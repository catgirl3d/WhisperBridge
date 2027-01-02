"""Supported API provider catalog."""

import re
from enum import Enum

# How the API keys of a provider begin, and the same in words for the user. Kept on purpose, although the
# provider would refuse a wrong key itself: a key pasted into the wrong field must not go to another provider.
# Lengths and characters are not checked, no provider documents them.
_KEY_LOOKS = {
    "openai": (r"sk-", "begin with 'sk-'"),
    # Google AI Studio issues only "AQ." keys since May 28, 2026, the older ones still work
    "google": (r"AQ\.|AIza", "begin with 'AQ.' or 'AIza'"),
    "deepl": (
        r"[0-9A-Fa-f]{8}(-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}",
        "look like '279a2e9d-83b3-c416-7e2d-f721593e42a0', the free ones end with ':fx'",
    ),
    "custom": (r"\S", "can be any text"),
}


class APIProvider(str, Enum):
    """Supported API providers."""

    OPENAI = "openai"
    GOOGLE = "google"
    DEEPL = "deepl"
    CUSTOM = "custom"

    @property
    def label(self) -> str:
        """Name to show in the UI."""
        return {"openai": "OpenAI", "google": "Google", "deepl": "DeepL", "custom": "Custom"}[self.value]

    @property
    def key_look(self) -> str:
        """What the API keys look like, to show in the UI after the word "keys"."""
        return _KEY_LOOKS[self.value][1]

    def accepts_key(self, api_key: str) -> bool:
        """Whether the API key looks like one of this provider."""
        return re.match(_KEY_LOOKS[self.value][0], api_key) is not None


def get_supported_provider_values() -> list[str]:
    """Return provider values in their user-facing order."""
    return [provider.value for provider in APIProvider]


__all__ = ["APIProvider", "get_supported_provider_values"]
