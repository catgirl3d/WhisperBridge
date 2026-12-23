"""Translation utilities for WhisperBridge.

The response of the translation service and cleanup of the model's answer.
"""

from dataclasses import dataclass
from typing import Optional

from ..core.api_manager.errors import APIError


@dataclass
class TranslationResponse:
    """Response data from translation API."""

    success: bool
    translated_text: str = ""
    error: Optional[APIError] = None


def parse_gpt_response(response_text: str) -> str:
    """Parse and clean GPT response text."""
    if not response_text:
        return ""

    # Remove common prefixes that GPT might add
    prefixes_to_remove = [
        "Translation:",
        "Translated text:",
        "Here's the translation:",
        "The translation is:",
    ]

    text = response_text.strip()

    for prefix in prefixes_to_remove:
        if text.lower().startswith(prefix.lower()):
            text = text[len(prefix):].strip()
            break

    # Remove quotes if the entire response is quoted
    if text.startswith('"') and text.endswith('"'):
        text = text[1:-1].strip()
    elif text.startswith("'") and text.endswith("'"):
        text = text[1:-1].strip()

    return text
