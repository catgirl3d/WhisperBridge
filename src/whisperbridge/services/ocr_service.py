"""Recognizes text in a screenshot with the vision model of the provider chosen in the settings."""

from dataclasses import dataclass
from typing import Optional

from loguru import logger
from PIL import Image

from ..core.api_manager import get_api_manager
from ..core.api_manager.errors import APIError, APIErrorType, IncompleteAnswer, classify_error
from ..utils.image_utils import to_data_url_jpeg
from .config_service import config_service

INSTRUCTION = "Extract the text as-is. Keep natural reading order. Return only the text."


@dataclass
class OCRResult:
    text: str = ""
    error: Optional[APIError] = None


def recognize_text(image: Image.Image) -> OCRResult:
    """Never raises: a failed request, or an image without text, is a result with an error. A cut off answer has both."""
    logger.info(f"Recognizing text in an image of {image.width}x{image.height}")
    try:
        settings = config_service.get_settings()
        messages = [
            {"role": "system", "content": settings.ocr_llm_prompt or INSTRUCTION},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": INSTRUCTION},
                    {"type": "image_url", "image_url": {"url": to_data_url_jpeg(image, max_edge=1280, quality=80)}},
                ],
            },
        ]
        # DeepL has no such setting: the API manager says that it cannot read images
        model = getattr(settings, f"{settings.api_provider}_vision_model", "")
        api_manager = get_api_manager()
        response = api_manager.make_vision_request(messages, model)
        text = api_manager.extract_text_from_response(response).strip()
    except Exception as e:
        logger.error(f"Text recognition failed: {e}")
        return OCRResult(e.text.strip() if isinstance(e, IncompleteAnswer) else "", classify_error(e))

    logger.info(f"Recognized {len(text)} characters")
    if not text:
        return OCRResult(error=APIError(APIErrorType.UNKNOWN, "No text found in the selected area"))
    return OCRResult(text)
