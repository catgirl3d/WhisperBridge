"""Copy-translate against a fake desktop that copies on Ctrl+C the way Windows does. No real keys, clipboard or time."""

from types import SimpleNamespace
from unittest.mock import Mock

import pyperclip
import pytest
from pynput.keyboard import Controller

from whisperbridge.core.api_manager.errors import APIError, APIErrorType
from whisperbridge.services import copy_translate_service
from whisperbridge.services.config_service import config_service
from whisperbridge.services.translation_service import TranslationResponse, TranslationService

SHIFT, CTRL, ALT, C, J, F8 = 0x10, 0x11, 0x12, 0x43, 0x4A, 0x77
NOTHING_COPIED = "Copy-translate: no text was copied"
TRANSLATED = TranslationResponse("привет")


class HotkeysStandIn:
    paused = False

    def set_paused(self, paused):
        self.paused = paused


class FakeDesktop:
    """A selection, a clipboard, a keyboard and a clock that only moves when somebody sleeps."""

    def __init__(self, hotkeys):
        self.hotkeys = hotkeys
        self.selection = "hello"  # None: nothing is selected
        self.clipboard = ""
        self.number = 0
        self.held = {}  # physically held key -> time of its release, None: never
        self.sent = {}  # key pressed by the program under test -> time
        self.now = 0.0
        self.copy_delay = 0.0
        self.fill_delay = None  # set: the clipboard is emptied first and filled this much later
        self.busy_time = 0.0  # how long the clipboard cannot be read after the copying
        self.busy_until = 0.0
        self.broken_c = False  # pressing C fails once
        self.clipboard_changes = []  # (time, new text), may be set by a test for another program

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        if self.now > 60:
            pytest.fail("the service is still waiting after a minute")
        self._change_clipboard()

    def get_async_key_state(self, vk):
        return 0x8000 if self._is_held(vk) else 0

    def get_clipboard_sequence_number(self):
        return self.number

    def paste(self):
        if self.now < self.busy_until:
            raise pyperclip.PyperclipWindowsException("Error calling OpenClipboard")
        return self.clipboard

    def handle_key(self, vk, is_press):
        if not self.hotkeys.paused:
            pytest.fail(f"key {vk} was sent while the hotkeys were active")  # not an Exception: run() cannot swallow it
        if not is_press:
            self.sent.pop(vk, None)
            return
        if vk == C and self.broken_c:
            self.broken_c = False
            raise OSError("SendInput failed")
        self.sent[vk] = self.now
        if vk == C and {key for key in {*self.sent, *self.held} if self._is_down(key)} == {CTRL, C}:
            self._copy()

    def _is_held(self, vk):
        return vk in self.held and (self.held[vk] is None or self.now < self.held[vk])

    def _is_down(self, vk):
        """The user letting go of a key also ends a press of it that was sent before."""
        let_go = self.held.get(vk) is not None and self.sent.get(vk, 0) <= self.held[vk] <= self.now
        return self._is_held(vk) or (vk in self.sent and not let_go)

    def _copy(self):
        if self.selection is None:
            return
        text = self.selection
        start = self.now + self.copy_delay
        if self.fill_delay is not None:
            self.clipboard_changes.append((start, ""))
            start += self.fill_delay
        self.clipboard_changes.append((start, text))
        self._change_clipboard()

    def _change_clipboard(self):
        while self.clipboard_changes and self.clipboard_changes[0][0] <= self.now:
            self.clipboard = self.clipboard_changes.pop(0)[1]
            self.number += 1
            self.busy_until = self.now + self.busy_time


@pytest.fixture
def hotkeys():
    return HotkeysStandIn()


@pytest.fixture
def desktop(hotkeys, monkeypatch):
    desktop = FakeDesktop(hotkeys)

    class FakeController(Controller):
        def _handle(self, key, is_press):
            desktop.handle_key(key.vk, is_press)

    user32 = SimpleNamespace(
        GetAsyncKeyState=desktop.get_async_key_state, GetClipboardSequenceNumber=desktop.get_clipboard_sequence_number
    )
    replacements = {
        "ctypes": SimpleNamespace(windll=SimpleNamespace(user32=user32)),
        "time": SimpleNamespace(monotonic=desktop.monotonic, sleep=desktop.sleep),
        "pyperclip": SimpleNamespace(
            paste=desktop.paste,
            PyperclipException=pyperclip.PyperclipException,
            PyperclipWindowsException=pyperclip.PyperclipWindowsException,
        ),
        "Controller": FakeController,
    }
    for name, replacement in replacements.items():
        monkeypatch.setattr(copy_translate_service, name, replacement)
    return desktop


@pytest.fixture
def translator(monkeypatch):
    translator = Mock(spec=TranslationService)
    translator.translate_text.return_value = TRANSLATED
    monkeypatch.setattr(copy_translate_service, "get_translation_service", lambda: translator)
    return translator


@pytest.fixture
def notifier(monkeypatch):
    notifier = Mock()
    monkeypatch.setattr(copy_translate_service, "get_notification_service", lambda: notifier)
    return notifier


@pytest.fixture
def results():
    return []


@pytest.fixture
def service(desktop, translator, notifier, hotkeys, results):
    service = copy_translate_service.CopyTranslateService(hotkeys)
    service.result_ready.connect(lambda *result: results.append(result))
    return service


def test_selected_text_is_translated_with_the_languages_of_the_settings(service, translator, hotkeys, results):
    config_service.update_settings({"ui_source_language": "de", "ui_target_language": "fr"})

    service.run()

    translator.translate_text.assert_called_once_with("hello", ui_source_lang="de", ui_target_lang="fr")
    assert results == [("hello", "привет", None)]
    assert not hotkeys.paused


def test_text_that_is_already_in_the_clipboard_is_translated_too(service, desktop, results):
    desktop.clipboard = "hello"

    service.run()

    assert results == [("hello", "привет", None)]


@pytest.mark.parametrize("selection", [None, "  \r\n\t "], ids=["nothing selected", "only spaces"])
def test_warning_when_no_text_was_copied(service, desktop, translator, notifier, hotkeys, results, selection):
    desktop.selection = selection
    desktop.clipboard = "old text"

    service.run()

    notifier.warning.assert_called_once_with(NOTHING_COPIED)
    translator.translate_text.assert_not_called()
    assert results == []
    assert not hotkeys.paused


def test_text_copied_by_another_program_before_our_ctrl_c_is_not_taken(service, desktop, notifier, results):
    desktop.selection = None
    desktop.held = {SHIFT: 1.0}
    desktop.clipboard_changes = [(0.5, "not ours")]

    service.run()

    assert desktop.clipboard == "not ours"
    assert results == []
    notifier.warning.assert_called_once_with(NOTHING_COPIED)


@pytest.mark.parametrize(
    ("hotkey", "held"),
    [
        ("ctrl+shift+j", {CTRL: 0.2}),
        ("ctrl+shift+j", {SHIFT: 1.0}),
        ("ctrl+alt+j", {ALT: 1.0}),
        ("ctrl+shift+j", {CTRL: 0.3, SHIFT: 0.3, J: 1.2}),
        ("f8", {F8: 1.0}),
    ],
    ids=["ctrl", "shift", "alt", "main key", "no modifiers"],
)
def test_keys_of_the_hotkey_that_are_still_held_are_waited_for(service, desktop, results, hotkey, held):
    config_service.update_settings({"copy_translate_hotkey": hotkey})
    desktop.held = held

    service.run()

    assert results == [("hello", "привет", None)]


@pytest.mark.parametrize("key", [SHIFT, J], ids=["shift", "main key"])
def test_key_that_never_comes_up_does_not_hang_the_service(service, desktop, notifier, hotkeys, key):
    desktop.held = {key: None}

    service.run()

    notifier.warning.assert_called_once_with(NOTHING_COPIED)
    assert not hotkeys.paused


@pytest.mark.parametrize(
    "slowness", [{"fill_delay": 0.3}, {"busy_time": 0.3}], ids=["emptied first, filled later", "clipboard busy at first"]
)
def test_waits_for_a_program_that_is_still_writing_the_clipboard(service, desktop, results, slowness):
    vars(desktop).update(slowness)

    service.run()

    assert results == [("hello", "привет", None)]


def test_failed_key_press_releases_ctrl_and_does_not_break_the_next_run(service, desktop, notifier, hotkeys, results):
    desktop.broken_c = True

    service.run()

    assert desktop.sent == {}
    assert not hotkeys.paused
    notifier.error.assert_called_once_with("Copy-translate failed: SendInput failed")

    service.run()

    assert results == [("hello", "привет", None)]


@pytest.mark.parametrize(("timeout_ms", "expected"), [(2000, [("hello", "привет", None)]), (1000, [])])
def test_waits_for_a_slow_program_as_long_as_the_settings_say(service, desktop, notifier, results, timeout_ms, expected):
    config_service.update_settings({"clipboard_poll_timeout_ms": timeout_ms})
    desktop.copy_delay = 1.5

    service.run()

    assert results == expected
    assert [call.args for call in notifier.warning.call_args_list] == ([] if expected else [(NOTHING_COPIED,)])


def test_missing_api_key_is_reported_with_the_original_text(desktop, hotkeys, notifier, results, monkeypatch):
    """No key at all: the real translation service refuses by itself, and the text is shown with that error."""
    from whisperbridge.core import api_manager
    from whisperbridge.services import translation_service

    monkeypatch.setattr(api_manager, "_api_manager", None)  # a fresh manager that knows no key
    monkeypatch.setattr(translation_service, "_translation_service", None)
    api_manager.init_api_manager()
    service = copy_translate_service.CopyTranslateService(hotkeys)
    service.result_ready.connect(lambda *result: results.append(result))

    service.run()

    assert results == [
        ("hello", "", APIError(APIErrorType.UNKNOWN, "The configured API provider 'openai' is not available. Please check your API key in the settings."))
    ]


def test_error_of_a_failed_translation_is_emitted(service, translator, results):
    error = APIError(APIErrorType.TIMEOUT, "Request timed out.")
    translator.translate_text.return_value = TranslationResponse(error=error)

    service.run()

    assert results == [("hello", "", error)]


def test_press_during_a_translation_is_ignored(service, translator, results):
    def press_again_while_translating(*args, **kwargs):
        translator.translate_text.side_effect = None  # so that a broken guard does not recurse forever
        service.run()
        service.run()
        return TRANSLATED

    translator.translate_text.side_effect = press_again_while_translating

    service.run()

    assert translator.translate_text.call_count == 1
    assert results == [("hello", "привет", None)]

    service.run()

    assert len(results) == 2


def test_exception_of_the_translation_is_shown_and_does_not_break_the_next_run(service, translator, notifier, results):
    translator.translate_text.side_effect = [RuntimeError("boom"), TRANSLATED]

    service.run()

    notifier.error.assert_called_once_with("Copy-translate failed: boom")
    assert results == []

    service.run()

    assert results == [("hello", "привет", None)]


def test_no_user_text_gets_into_the_log(service, desktop, translator, results, loguru_caplog):
    desktop.clipboard = "previous secret"
    desktop.selection = "selected secret"
    translator.translate_text.return_value = TranslationResponse("translated secret")

    service.run()

    assert results == [("selected secret", "translated secret", None)]
    assert "characters copied" in loguru_caplog.text
    assert "secret" not in loguru_caplog.text
