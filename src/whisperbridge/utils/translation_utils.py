"""Translation utilities for WhisperBridge.

The response of the translation service and cleanup of the model's answer.
"""

import re
from dataclasses import dataclass
from typing import Optional

from ..core.api_manager.errors import APIError


@dataclass
class TranslationResponse:
    """Response data from translation API."""

    success: bool
    translated_text: str = ""
    error: Optional[APIError] = None


def _strip_quotes(text: str) -> str:
    """Remove the quotes around the whole text. In `"Yes" or "no"` the first and the last one are not a pair, so they stay."""
    for quote in "\"'":
        if len(text) > 1 and text.startswith(quote) and text.endswith(quote):
            inner = text[1:-1]
            # Is the first quote closed inside and another one opened? An apostrophe inside a word is not a quote
            closed_inside = re.match(rf"(?:[^{quote}]|(?<=\w){quote}(?=\w))*(?<=\S){quote}(?!\w)[^{quote}]*(?<!\w){quote}", inner)
            return text if closed_inside else inner.strip()
    return text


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

    return _strip_quotes(text)
