"""Copy-translate: copies the text selected in any program and translates it. Windows only, like the hotkeys that start it."""

import ctypes
import time

import pyperclip
from loguru import logger
from pynput.keyboard import Controller, Key, KeyCode
from PySide6.QtCore import QObject, Signal

from ..core.api_manager.errors import APIError, APIErrorType
from ..utils.keyboard_utils import KeyboardUtils
from .config_service import config_service
from .notification_service import get_notification_service
from .translation_service import get_translation_service

MODIFIER_KEYS = {0x10, 0x11, 0x12}  # Shift, Ctrl, Alt
C_KEY = KeyCode.from_vk(0x43)  # a character would depend on the keyboard layout
POLL_INTERVAL = 0.05


class CopyTranslateService(QObject):
    """Works in the hotkey thread; the signal brings the result to the main one."""

    result_ready = Signal(str, str, object)  # original text, translated text, APIError or None

    def __init__(self, hotkey_service):
        super().__init__()
        self._hotkey_service = hotkey_service
        self._running = False

    def run(self):
        """Translate the selected text. Presses are ignored until the previous one is done."""
        if self._running:
            logger.info("Copy-translate is still busy with the previous text")
            return
        self._running = True
        try:
            text = self._copy_selected_text()
            if text:
                self._translate(text)
            else:
                get_notification_service().warning("Copy-translate: no text was copied")
        except Exception as e:
            logger.exception("Copy-translate failed")
            get_notification_service().error(f"Copy-translate failed: {e}")
        finally:
            self._running = False

    def _copy_selected_text(self) -> str:
        """Press Ctrl+C in the active program and return what it copied, "" if there was nothing to copy."""
        get_copy_number = ctypes.windll.user32.GetClipboardSequenceNumber  # grows even if the same text is copied again

        self._hotkey_service.set_paused(True)  # or the hotkeys would react to our own Ctrl+C
        try:
            self._wait_until_keys_are_released()
            number_before = get_copy_number()
            self._press_ctrl_c()
        finally:
            self._hotkey_service.set_paused(False)

        deadline = time.monotonic() + config_service.get_settings().clipboard_poll_timeout_ms / 1000
        while time.monotonic() < deadline:
            time.sleep(POLL_INTERVAL)
            if get_copy_number() == number_before:
                continue
            try:
                text = pyperclip.paste()
            except pyperclip.PyperclipException:
                continue  # the program is still writing
            if text.strip():
                return text
        return ""

    @staticmethod
    def _wait_until_keys_are_released():
        """Held keys of the hotkey would turn Ctrl+C into another combination."""
        keys = MODIFIER_KEYS | KeyboardUtils.get_vks_for_hotkey(config_service.get_settings().copy_translate_hotkey)
        is_down = ctypes.windll.user32.GetAsyncKeyState
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and any(is_down(key) & 0x8000 for key in keys):
            time.sleep(POLL_INTERVAL)
        time.sleep(0.15)  # the active program has to notice the release too

    @staticmethod
    def _press_ctrl_c():
        """The pauses are for remote desktops, which lose keys that come too fast."""
        keyboard = Controller()
        with keyboard.pressed(Key.ctrl):
            time.sleep(0.1)
            with keyboard.pressed(C_KEY):
                time.sleep(0.05)
            time.sleep(0.05)

    def _translate(self, text: str):
        logger.info(f"Copy-translate: {len(text)} characters copied")
        service = get_translation_service()
        if not service.is_available:
            self.result_ready.emit(text, "", APIError(APIErrorType.UNKNOWN, "Translation service not configured"))
            return

        get_notification_service().info("Translating...")
        settings = config_service.get_settings()
        response = service.translate_text(
            text, ui_source_lang=settings.ui_source_language, ui_target_lang=settings.ui_target_language
        )
        self.result_ready.emit(text, response.translated_text, response.error)
