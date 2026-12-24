"""Translates and restyles text with the provider chosen in the settings."""

from dataclasses import dataclass
from typing import Optional

from loguru import logger

from ..core.api_manager import get_api_manager
from ..core.api_manager.errors import APIError, IncompleteAnswer, classify_error
from ..core.config import is_llm_provider
from ..utils.language_utils import detect_language
from .config_service import config_service

STYLE_LANGUAGE_POLICY = """Important language policy:
- Detect the input language and return the rewritten text in the same language.
- Do not translate into another language.
- Output only the rewritten text without explanations."""


@dataclass
class TranslationResponse:
    success: bool
    translated_text: str = ""
    error: Optional[APIError] = None


class TranslationService:
    """Never raises: a failed request is a response with an error. A cut off answer has both the text and the error."""

    def __init__(self):
        self._api_manager = get_api_manager()

    @property
    def is_available(self) -> bool:
        """Whether there is a client for the configured provider."""
        return self._api_manager.has_current_provider()

    def translate_text(self, text: str, ui_source_lang: str, ui_target_lang: str) -> TranslationResponse:
        """Translate the text. Auto-swap, if it is on, matters more than the selected languages."""
        logger.info(f"Translating {len(text)} characters")
        try:
            source, target = self._choose_languages(text, ui_source_lang, ui_target_lang)
            settings = config_service.get_settings()
            if is_llm_provider(settings.api_provider):
                translated = self._ask_model(settings.system_prompt, self._translation_prompt(text, source, target))
            else:
                # DeepL takes the bare text
                translated = self._send([{"role": "user", "content": text}], source_lang=source, target_lang=target)
            return TranslationResponse(success=True, translated_text=translated)
        except Exception as e:
            logger.error(f"Translation failed: {e}")
            return self._failed(e)

    def style_text(self, text: str, style_name: str) -> TranslationResponse:
        """Rewrite the text in one of the styles from the settings, in its own language."""
        logger.info(f"Rewriting {len(text)} characters in style '{style_name}'")
        try:
            system_prompt = f"{self._style_prompt(style_name)}\n\n{STYLE_LANGUAGE_POLICY}"
            language = detect_language(text)
            if language:
                system_prompt += f"\n- Input language code: {language}. Respond in {language}."
            rewritten = self._ask_model(system_prompt, f"Text to rewrite:\n{text}\n")
            return TranslationResponse(success=True, translated_text=rewritten)
        except Exception as e:
            logger.error(f"Styling failed: {e}")
            return self._failed(e)

    @staticmethod
    def _choose_languages(text: str, source: str, target: str) -> tuple[str, str]:
        detected = detect_language(text)
        if config_service.get_settings().auto_swap_en_ru and detected in ("en", "ru"):
            return detected, "ru" if detected == "en" else "en"
        if source == "auto" and detected:
            source = detected
        return source, target

    @staticmethod
    def _translation_prompt(text: str, source: str, target: str) -> str:
        if source == "auto":
            task = (
                f"Translate the following text to {target}.\n"
                f"If the source language is already {target}, return the original text unchanged."
            )
        else:
            task = f"Translate the following text from {source} to {target}."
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

    @staticmethod
    def _failed(error: Exception) -> TranslationResponse:
        text = error.text.strip() if isinstance(error, IncompleteAnswer) else ""
        return TranslationResponse(success=False, translated_text=text, error=classify_error(error))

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
