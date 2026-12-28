"""Translates and restyles text with the provider chosen in the settings."""

import re
from dataclasses import dataclass
from typing import Optional

from loguru import logger

from ..core.api_manager import get_api_manager
from ..core.api_manager.errors import APIError, IncompleteAnswer, classify_error
from ..core.config import is_llm_provider
from ..utils.language_utils import get_language_name
from .config_service import config_service

STYLE_LANGUAGE_POLICY = """Important language policy:
- Detect the input language and return the rewritten text in the same language.
- Do not translate into another language.
- Output only the rewritten text without explanations."""


@dataclass
class TranslationResponse:
    translated_text: str = ""
    error: Optional[APIError] = None


class TranslationService:
    """Never raises: a failed request is a response with an error. A cut off answer has both the text and the error."""

    def __init__(self):
        self._api_manager = get_api_manager()

    def translate_text(self, text: str, ui_source_lang: str, ui_target_lang: str) -> TranslationResponse:
        """Translate the text. Auto-swap, if it is on, matters more than the selected languages."""
        logger.info(f"Translating {len(text)} characters")
        try:
            settings = config_service.get_settings()
            source, target = ui_source_lang, ui_target_lang
            if settings.auto_swap_en_ru:
                source, target = None, self._swap_target(text)
            if is_llm_provider(settings.api_provider):
                translated = self._ask_model(settings.system_prompt, self._translation_prompt(text, source, target))
            else:
                translated = self._ask_deepl(text, source, target)
            return TranslationResponse(translated)
        except Exception as e:
            logger.error(f"Translation failed: {e}")
            return self._failed(e)

    def style_text(self, text: str, style_name: str) -> TranslationResponse:
        """Rewrite the text in one of the styles from the settings, in its own language."""
        logger.info(f"Rewriting {len(text)} characters in style '{style_name}'")
        try:
            system_prompt = f"{self._style_prompt(style_name)}\n\n{STYLE_LANGUAGE_POLICY}"
            rewritten = self._ask_model(system_prompt, f"Text to rewrite:\n{text}\n")
            return TranslationResponse(rewritten)
        except Exception as e:
            logger.error(f"Styling failed: {e}")
            return self._failed(e)

    @staticmethod
    def _swap_target(text: str) -> Optional[str]:
        """Auto-swap by the alphabet. None for a text with both: "Скинь log файла", "Привет means hi"."""
        if not re.search("[\u0400-\u04ff]", text):
            return "ru"
        if not re.search("[A-Za-z]", text):
            return "en"
        return None

    @staticmethod
    def _translation_prompt(text: str, source: Optional[str], target: Optional[str]) -> str:
        """`source` is None if the text is certainly not in the target language, `target` is None if the model has to choose it."""
        if target is None:
            # Only when it is needed: with a condition in the task the model sometimes follows the text instead of translating it
            task = (
                "Translate the following text into Russian if it is mostly in English, "
                "or into English if it is mostly in any other language."
            )
        elif source is None:
            task = f"Translate the following text to {get_language_name(target)}."
        elif source == "auto":
            language = get_language_name(target)
            task = (
                f"Translate the following text to {language}.\n"
                f"If the source language is already {language}, return the original text unchanged."
            )
        else:
            task = f"Translate the following text from {get_language_name(source)} to {get_language_name(target)}."
        # In the request itself, because the system prompt can be changed in the settings.
        # No "Translation:" at the end, or the model would repeat it in the answer
        return f"{task}\nReturn only the translated text.\n\nText to translate:\n{text}\n"

    @staticmethod
    def _style_prompt(style_name: str) -> str:
        """Prompt of the style with this name, or of the first one if it is gone from the settings."""
        styles = config_service.get_settings().text_styles
        if not styles:
            raise ValueError("No style presets configured. Please add styles in settings.")
        style = next((s for s in styles if s.get("name", "").strip().lower() == style_name.strip().lower()), None)
        if style is None:
            style = styles[0]
            logger.warning(f"Style '{style_name}' not found, using '{style.get('name', '')}'")
        prompt = style.get("prompt", "").strip()
        if not prompt:
            raise ValueError(f"Selected style '{style.get('name', '')}' has empty prompt")
        return prompt

    def _ask_model(self, system_prompt: str, user_prompt: str) -> str:
        settings = config_service.get_settings()
        return self._send(
            [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
            model_hint=getattr(settings, f"{settings.api_provider}_model"),
        )

    def _ask_deepl(self, text: str, source: Optional[str], target: Optional[str]) -> str:
        messages = [{"role": "user", "content": text}]  # DeepL takes the bare text
        if target is None:
            response = self._api_manager.make_translation_request(messages=messages, target_lang="en")
            if response.detected_language != "EN":
                return self._api_manager.extract_text_from_response(response).strip()
            target = "ru"
        return self._send(messages, source_lang=source, target_lang=target)

    @staticmethod
    def _failed(error: Exception) -> TranslationResponse:
        text = error.text.strip() if isinstance(error, IncompleteAnswer) else ""
        return TranslationResponse(text, classify_error(error))

    def _send(self, messages: list[dict], **kwargs) -> str:
        response = self._api_manager.make_translation_request(messages=messages, **kwargs)
        return self._api_manager.extract_text_from_response(response).strip()


_translation_service: Optional[TranslationService] = None


def get_translation_service() -> TranslationService:
    """Get the global translation service instance."""
    global _translation_service
    if _translation_service is None:
        _translation_service = TranslationService()
    return _translation_service
