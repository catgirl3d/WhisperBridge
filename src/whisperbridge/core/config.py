"""
Configuration module for WhisperBridge.

This module handles application configuration, settings loading,
and environment variable management.
"""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional
from urllib.parse import urlparse

from loguru import logger
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .provider_catalog import APIProvider, get_supported_provider_values

# Supported API providers, derived from the catalog.
SUPPORTED_PROVIDERS: List[str] = get_supported_provider_values()

TRANSLATOR_FONT_SIZE_DEFAULT = 9
TRANSLATOR_FONT_SIZE_MIN = 8
TRANSLATOR_FONT_SIZE_MAX = 32

API_TIMEOUT_DEFAULT = 30
API_TIMEOUT_MIN = 1
API_TIMEOUT_MAX = 60


def normalize_base_url(url: str) -> str:
    """Base URL of an OpenAI-compatible API, even when the user pasted the full /chat/completions endpoint."""
    url = url.strip().rstrip("/")
    suffix = "/chat/completions"
    if url.endswith(suffix):
        url = url[: -len(suffix)].rstrip("/")
    return url


def is_valid_base_url(url: str) -> bool:
    """An http(s) URL with a host and a correct port, without spaces, a login, a query or a fragment."""
    url = normalize_base_url(url)
    try:
        parsed = urlparse(url)
        parsed.port  # raises ValueError if it is not a number
    except ValueError:
        return False
    return (
        parsed.scheme in ("http", "https")
        and bool(parsed.hostname)
        and "@" not in parsed.netloc
        and not any(char.isspace() or char in "?#" for char in url)
    )


def normalize_translator_font_size(value: Any) -> int:
    """Return a safe translator font size clamped to the supported range."""
    if isinstance(value, bool):
        return TRANSLATOR_FONT_SIZE_DEFAULT

    if isinstance(value, int):
        font_size = value
    elif isinstance(value, float):
        font_size = int(value)
    elif isinstance(value, str) and value.strip():
        try:
            font_size = int(value.strip())
        except ValueError:
            return TRANSLATOR_FONT_SIZE_DEFAULT
    else:
        return TRANSLATOR_FONT_SIZE_DEFAULT

    return max(TRANSLATOR_FONT_SIZE_MIN, min(TRANSLATOR_FONT_SIZE_MAX, font_size))


@dataclass(frozen=True)
class OpenAIModelPolicy:
    """Single source of truth for selectable OpenAI model policy."""

    minimum_version: tuple[int, int]
    default_model: str


OPENAI_MODEL_POLICY = OpenAIModelPolicy(
    minimum_version=(5, 4),
    default_model="gpt-5.4-mini",
)


def model_version(model_id: str) -> Optional[tuple[int, int]]:
    """(5, 4) for "gpt-5.4-mini", (4, 0) for "gemini-4-neon", None for a name without a version."""
    match = re.match(r"(?:gpt|chatgpt|gemini)-(\d+)(?:\.(\d+))?", model_id.lower())
    return (int(match.group(1)), int(match.group(2) or 0)) if match else None


def filter_openai_model_selection(model_ids: List[str]) -> List[str]:
    """Keep the current model families while allowing future GPT versions."""
    return [m for m in model_ids if (model_version(m) or (0, 0)) >= OPENAI_MODEL_POLICY.minimum_version]


# Models that do other work than reading and writing text, and old copies ("-001", "-preview-05-20").
# Live and embedding models are not here: they cannot be called the usual way and never get into the list.
GOOGLE_MODEL_EXCLUDE_DEFAULT: List[str] = [
    "image",
    "nano-banana",
    "omni",
    "transcribe",
    "decision",
    "audio",
    "tts",
    "robotics",
    "001",
    "exp",
    "preview-",
]

# Only words that can follow a current version: older families are dropped by OPENAI_MODEL_POLICY,
# and names of other kinds ("whisper-1", "gpt-image-2") have no version after "gpt-"
OPENAI_MODEL_EXCLUDE_DEFAULT: List[str] = [
    "audio",
    "tts",
    "realtime",
    "image",
    "codex",
    "-transcribe",
    "-search",
    "preview",
    "-pro",
    "-202",  # dated copies: "gpt-5.5-2026-04-23"
    "-latest",
]

OPENAI_REASONING_EFFORT_OPTIONS: List[str] = [
    "not_set",
    "none",
    "low",
    "medium",
    "high",
    "xhigh",
]

# How long Gemini 3 and newer think. Some models refuse "minimal". The library does not know "xhigh" yet
GoogleReasoningEffort = Literal["not_set", "minimal", "low", "medium", "high"]


class Settings(BaseSettings):
    """Application settings model with comprehensive validation."""

    # API Settings
    openai_api_key: Optional[str] = Field(
        default=None, description="OpenAI API key (stored securely)"
    )
    google_api_key: Optional[str] = Field(
        default=None, description="Google Generative AI API key (stored securely)"
    )
    deepl_api_key: Optional[str] = Field(
        default=None, description="DeepL API key (stored securely)"
    )
    custom_api_key: Optional[str] = Field(
        default=None, description="API key of a custom OpenAI-compatible provider (stored securely)"
    )
    deepl_plan: str = Field(default="free", description="DeepL plan type ('free' or 'pro')")
    api_provider: str = Field(default="openai", description="API provider")
    custom_base_url: str = Field(default="", description="Base URL of a custom OpenAI-compatible API")
    openai_model: str = Field(
        default=OPENAI_MODEL_POLICY.default_model,
        description="Default OpenAI model",
    )
    openai_reasoning_effort: str = Field(
        default="not_set",
        description="OpenAI reasoning effort; not_set omits the parameter from the request",
    )
    google_model: str = Field(default="gemini-2.5-flash", description="Default Google model")
    google_reasoning_effort: GoogleReasoningEffort = Field(
        default="low",
        description="Google reasoning effort; not_set omits the parameter from the request",
    )
    custom_model: str = Field(default="", description="Model of a custom OpenAI-compatible provider")
    custom_vision_model: str = Field(
        default="", description="Vision model of a custom OpenAI-compatible provider for OCR"
    )
    api_timeout: int = Field(default=API_TIMEOUT_DEFAULT, description="API request timeout in seconds")
    # Overlay UI-specific language selections (do not affect core behavior)
    # - ui_source_language: "auto" or explicit ISO code
    # - ui_target_language: explicit ISO code
    ui_source_language: str = Field(default="auto", description="Overlay UI source language ('auto' or ISO code)")
    ui_target_language: str = Field(default="en", description="Overlay UI explicit target language (ISO code)")

    # Translation behavior flags
    # When True, every translation chooses its languages by itself instead of using those of the window:
    # - A text without Cyrillic letters is translated to Russian
    # - A text with Cyrillic and no Latin letters is translated to English
    # - For a text with both the model chooses (DeepL is asked for English, then for Russian if the text was English)
    auto_swap_en_ru: bool = Field(
        default=True,
        description="If enabled, translations choose between English and Russian by the alphabet of the text",
    )

    # Hotkeys
    translate_hotkey: str = Field(default="ctrl+shift+t", description="Translate hotkey")
    quick_translate_hotkey: str = Field(default="ctrl+shift+q", description="Quick translate hotkey (overlay translator)")
    copy_translate_hotkey: str = Field(default="ctrl+shift+j", description="Hotkey that copies selected text and translates it")

    # Copy-Translate enhancements
    auto_copy_translated: bool = Field(
        default=False, description="Automatically copy translated text to clipboard (hotkey mode)"
    )
    auto_copy_translated_overlay: bool = Field(
        default=False, description="Automatically copy translated text to clipboard (translator overlay window)"
    )
    clipboard_poll_timeout_ms: int = Field(
        default=2000,
        description="Clipboard polling timeout in milliseconds (used by clipboard monitoring)",
    )

    # System Prompt
    system_prompt: str = Field(
        default="You are a translation engine. Do not reason. Do not explain. Do not add any extra text. Only return the translated text.",
        description="System prompt for GPT translation",
    )

    # OCR Settings
    ocr_llm_prompt: str = Field(
        default="Extract plain text from the image in natural reading order. Output only the text.",
        description="Prompt for LLM-based OCR",
    )
    openai_vision_model: str = Field(
        default=OPENAI_MODEL_POLICY.default_model,
        description="OpenAI vision model for OCR",
    )
    google_vision_model: str = Field(default="gemini-2.5-flash", description="Google vision model for OCR")

    # UI Settings
    theme: str = Field(default="light", description="UI theme")
    overlay_window_geometry: Optional[List[int]] = Field(default=None, description="Overlay window geometry [x, y, width, height]")
    reader_window_geometry: Optional[List[int]] = Field(default=None, description="Reader window geometry [x, y, width, height]")

    # Translator UI Settings
    compact_view: bool = Field(default=False, description="Compact view for translator window (hides labels and buttons)")
    overlay_side_buttons_autohide: bool = Field(default=False, description="Auto-hide right-side buttons in compact mode (show on hover)")
    translator_font_size: int = Field(
        default=TRANSLATOR_FONT_SIZE_DEFAULT,
        description="Font size for both translator text fields in the overlay window.",
    )

    # General Settings
    show_notifications: bool = Field(default=True, description="Show notifications")

    # Logging Settings
    log_level: str = Field(default="INFO", description="Logging level")
    log_to_file: bool = Field(default=True, description="Log to file")
    max_log_size: int = Field(default=10, description="Max log file size in MB")

    # Text Stylist presets (name + prompt). Users can customize via settings dialog later.
    text_styles: List[Dict[str, str]] = Field(
        default=[
            {"name": "Formal", "prompt": "Rewrite the following text in a formal, business-like tone. Preserve meaning. Only return the rewritten text."},
            {"name": "Friendly", "prompt": "Rewrite the following text in a warm, friendly, and conversational tone. Preserve meaning. Only return the rewritten text."},
            {"name": "Simplify", "prompt": "Simplify the following text using plain language while preserving meaning. Only return the simplified text."},
            {"name": "Shorten", "prompt": "Make the following text shorter and more concise, preserving key meaning. Only return the shortened text."},
        ],
        description="Preset styles for text rewriting (Text Stylist mode).",
    )

    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parent.parent.parent.parent / ".env",
        case_sensitive=False, validate_assignment=True, extra="ignore"
    )

    @field_validator("ui_source_language", "ui_target_language")
    @classmethod
    def validate_language(cls, v: str) -> str:
        """Validate language codes."""
        if v not in ["auto"] and len(v) != 2:
            raise ValueError(f"Invalid language code: {v}")
        return v

    @field_validator("translator_font_size", mode="before")
    @classmethod
    def validate_translator_font_size(cls, value: Any) -> int:
        """Clamp translator font size at the model boundary."""
        return normalize_translator_font_size(value)

    @field_validator("theme")
    @classmethod
    def validate_theme(cls, v: str) -> str:
        """Validate theme value."""
        valid_themes = ["light", "dark"]
        if v not in valid_themes:
            raise ValueError(f"Invalid theme: {v}. Must be one of {valid_themes}")
        return v

    @field_validator("openai_reasoning_effort", mode="before")
    @classmethod
    def validate_openai_reasoning_effort(cls, v: str) -> str:
        """Validate the configured OpenAI reasoning effort."""
        # Values of older versions
        if v == "auto":
            return "not_set"
        if v == "minimal":
            return "low"
        if v not in OPENAI_REASONING_EFFORT_OPTIONS:
            raise ValueError(
                f"Invalid OpenAI reasoning effort: {v}. "
                f"Must be one of {OPENAI_REASONING_EFFORT_OPTIONS}"
            )
        return v

    @field_validator("api_provider", mode="before")
    @classmethod
    def validate_api_provider(cls, v: Any) -> str:
        """Normalize invalid provider settings to the safe default."""
        normalized = v.strip().lower() if isinstance(v, str) else ""
        if normalized in SUPPORTED_PROVIDERS:
            return normalized

        default_provider = APIProvider.OPENAI.value
        logger.warning(
            "Invalid API provider {!r}; normalized to {!r}.",
            v,
            default_provider,
        )
        return default_provider

    @field_validator("custom_base_url")
    @classmethod
    def validate_custom_base_url(cls, v: str) -> str:
        """Allow empty; reject a Base URL that is not an http(s) URL with a host."""
        url = v.strip()
        if url and not is_valid_base_url(url):
            raise ValueError("custom_base_url is not a valid http(s) URL")
        return url

    @field_validator("clipboard_poll_timeout_ms")
    @classmethod
    def validate_clipboard_timeout(cls, v: int) -> int:
        """Validate clipboard polling timeout (ms). Must be between 500 and 10000."""
        try:
            iv = int(v)
        except Exception:
            raise ValueError("clipboard_poll_timeout_ms must be an integer")
        if iv < 500 or iv > 10000:
            raise ValueError("clipboard_poll_timeout_ms must be between 500 and 10000")
        return iv

    @field_validator("api_timeout")
    @classmethod
    def validate_api_timeout(cls, v: Any) -> int:
        """Validate API timeout (seconds). Must be between 1 and 60."""
        try:
            iv = int(v)
        except Exception:
            raise ValueError("api_timeout must be an integer")
        if iv < API_TIMEOUT_MIN or iv > API_TIMEOUT_MAX:
            raise ValueError(
                f"api_timeout must be between {API_TIMEOUT_MIN} and {API_TIMEOUT_MAX} seconds"
            )
        return iv

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, v: str) -> str:
        """Validate log level."""
        valid_levels = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
        if v.upper() not in valid_levels:
            raise ValueError(f"Invalid log level: {v}. Must be one of {valid_levels}")
        return v.upper()


def is_llm_provider(provider: str) -> bool:
    """Return True if provider is LLM-based (supports system prompts, stylist, model selection)."""
    return (provider or "").strip().lower() in ("openai", "google", "custom")


def get_config_path() -> Path:
    """Get the configuration directory path."""
    return Path.home() / ".whisperbridge"


def ensure_config_dir() -> Path:
    """Ensure the configuration directory exists."""
    config_path = get_config_path()
    config_path.mkdir(exist_ok=True)
    return config_path
