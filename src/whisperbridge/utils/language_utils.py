"""Languages the user can choose from."""

from dataclasses import dataclass
from typing import List


@dataclass
class Language:
    """Represents a supported language with its metadata."""
    code: str
    name: str
    icon_name: str


SUPPORTED_LANGUAGES: List[Language] = [
    Language(code="en", name="English", icon_name="en.png"),
    Language(code="ru", name="Russian", icon_name="ru.png"),
    Language(code="ua", name="Ukrainian", icon_name="ua.png"),
    Language(code="de", name="German", icon_name="de.png"),
    Language(code="fr", name="French", icon_name="fr.png"),
]


def get_supported_languages() -> List[Language]:
    """Returns a list of supported languages with their metadata."""
    return SUPPORTED_LANGUAGES


def get_language_name(code: str) -> str:
    """The name of a supported language, for any other one its code."""
    return next((language.name for language in SUPPORTED_LANGUAGES if language.code == code), code)
