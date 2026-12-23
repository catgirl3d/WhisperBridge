"""The whole application: what hotkeys, settings and background results do.

Real QtApp, services and windows. Stubs: tray icon, keyboard hook, screen, API clients.
"""

import threading

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QSystemTrayIcon
from pynput.keyboard import KeyCode

from whisperbridge.core.api_manager.errors import APIError, APIErrorType
from whisperbridge.core.updater import Update
from whisperbridge.services import app_services, copy_translate_service, hotkey_service, notification_service, ui_service
from whisperbridge.services.config_service import config_service
from whisperbridge.services.copy_translate_service import CopyTranslateService
from whisperbridge.services.translation_service import TranslationResponse
from whisperbridge.ui_qt import app as app_module
from whisperbridge.ui_qt import tray

CTRL, ALT, SHIFT = 17, 18, 16
INFO = QSystemTrayIcon.MessageIcon.Information


@pytest.fixture
def start_app(qtbot, mocker, monkeypatch):
    """Function that starts the application with the given settings."""
    apps = []
    messages = []
    for module in (hotkey_service, tray, ui_service):
        monkeypatch.setattr(module, "BUILD_OCR_ENABLED", True)
    monkeypatch.setattr(notification_service, "_notification_service", None)
    mocker.patch.object(hotkey_service.keyboard, "Listener")
    mocker.patch.object(app_services, "init_api_manager")
    mocker.patch.object(app_module, "get_api_manager")
    mocker.patch.object(app_module, "ThemeService")  # it would restyle the QApplication shared by all tests
    mocker.patch.object(QSystemTrayIcon, "show")
    mocker.patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=True)
    monkeypatch.setattr(
        QSystemTrayIcon, "showMessage", lambda self, title, message, icon, ms: messages.append((title, message, icon))
    )

    def start(**settings):
        config_service.update_settings(settings)
        app = app_module.QtApp()
        app.initialize()
        app.messages = messages
        apps.append(app)
        return app

    yield start
    for app in apps:
        app.shutdown()


def press(app, *keys):
    """Press and release keys the way the keyboard hook reports them: from its own thread."""

    def run():
        for key in keys:
            app.services.hotkey_service._on_press_raw(KeyCode.from_vk(key))
        for key in keys:
            app.services.hotkey_service._on_release_raw(KeyCode.from_vk(key))

    thread = threading.Thread(target=run)
    thread.start()
    thread.join()


def is_open(app, window="main"):
    windows = app.services.ui_service.overlay_windows
    return window in windows and windows[window].isVisible()


def test_window_hotkey_shows_and_hides_the_translator_and_can_be_changed(start_app, qtbot):
    app = start_app(quick_translate_hotkey="ctrl+shift+q")

    press(app, CTRL, SHIFT, ord("Q"))
    qtbot.waitUntil(lambda: is_open(app), timeout=2000)

    config_service.set_setting("quick_translate_hotkey", "ctrl+alt+w")
    press(app, CTRL, SHIFT, ord("Q"))
    qtbot.wait(100)
    assert is_open(app)

    press(app, CTRL, ALT, ord("W"))
    qtbot.waitUntil(lambda: not is_open(app), timeout=2000)


def test_ocr_hotkey_starts_the_selection(start_app, qtbot, mocker):
    mocker.patch.object(ui_service, "get_capture_service").return_value.capture_virtual_desktop.return_value.success = False
    app = start_app(translate_hotkey="ctrl+shift+o", ocr_enabled=True)
    start = mocker.patch.object(app.services.ui_service.selection_overlay, "start")

    press(app, CTRL, SHIFT, ord("O"))

    qtbot.waitUntil(lambda: start.called, timeout=2000)


def fake_copy_translate(mocker, response):
    """Selected text "hello" without sending any keys, answered by the translation service with the response."""
    mocker.patch.object(CopyTranslateService, "_copy_selected_text", return_value="hello")
    service = mocker.patch.object(copy_translate_service, "get_translation_service").return_value
    service.is_available = True
    service.translate_text.return_value = response


def test_copy_translate_hotkey_opens_a_window_with_the_result(start_app, qtbot, mocker):
    fake_copy_translate(mocker, TranslationResponse(success=True, translated_text="привет"))
    app = start_app(copy_translate_hotkey="ctrl+shift+c", auto_copy_translated=False)  # or the real clipboard is written

    press(app, CTRL, SHIFT, ord("C"))

    qtbot.waitUntil(lambda: is_open(app, "copy_translate"), timeout=2000)
    view = app.services.ui_service.overlay_windows["copy_translate"].view
    assert (view.original_text.toPlainText(), view.translated_text.toPlainText()) == ("hello", "привет")


def test_failed_copy_translate_is_named_in_the_window(start_app, qtbot, mocker):
    error = APIError(APIErrorType.TIMEOUT, "Request timed out.")
    fake_copy_translate(mocker, TranslationResponse(success=False, translated_text="", error=error))
    app = start_app(copy_translate_hotkey="ctrl+shift+c", openai_api_key="sk-" + "a" * 48, auto_copy_translated=False)

    press(app, CTRL, SHIFT, ord("C"))

    qtbot.waitUntil(lambda: is_open(app, "copy_translate"), timeout=2000)
    view = app.services.ui_service.overlay_windows["copy_translate"].view
    assert view.status_label.text() == "Request timed out"
    assert view.original_text.toPlainText() == "hello"


def test_ocr_switch_updates_the_tray_menu(start_app):
    app = start_app(ocr_enabled=False)
    action = app.services.ui_service.tray_manager.activate_ocr_action
    assert not action.isEnabled()

    config_service.set_setting("ocr_enabled", True)
    assert action.isEnabled()

    config_service.set_setting("ocr_enabled", False)
    assert not action.isEnabled()


def test_notification_from_a_background_thread_is_shown_by_the_tray(start_app, qtbot):
    app = start_app()

    thread = threading.Thread(target=lambda: app.services.notification_service.error("No network", "Translator"))
    thread.start()
    thread.join()

    qtbot.waitUntil(lambda: bool(app.messages), timeout=2000)
    assert app.messages == [("Translator", "No network", QSystemTrayIcon.MessageIcon.Critical)]


def test_notifications_follow_their_switch_at_start_and_later(start_app):
    app = start_app(show_notifications=False)
    app.services.notification_service.info("hidden")
    assert app.messages == []

    config_service.set_setting("show_notifications", True)
    app.services.notification_service.info("shown")
    assert app.messages == [("WhisperBridge", "shown", INFO)]

    config_service.set_setting("show_notifications", False)
    app.services.notification_service.info("hidden again")
    assert len(app.messages) == 1


def test_new_version_is_announced_and_a_failed_check_is_silent(start_app):
    app = start_app()

    app._on_startup_update_check(None, "no network")
    assert app.messages == []

    update = Update(**{name: "9.9.9" for name in Update.__annotations__})
    app._on_startup_update_check(update, "")
    ((_, message, _),) = app.messages
    assert "9.9.9" in message


def test_closing_the_last_window_leaves_the_app_in_the_tray(start_app):
    assert start_app().qt_app.quitOnLastWindowClosed() is False


@pytest.mark.parametrize("state", ["open", "collapsed", "closed"])
def test_window_positions_survive_a_real_exit(start_app, state):
    """Qt hides the windows itself when the app quits, before our shutdown code runs."""
    app = start_app()
    windows = app.services.ui_service
    windows.toggle_overlay()
    windows.show_overlay_window("hello", "привет", "copy_translate")
    windows.show_reader_window("привет")
    windows.overlay_windows["copy_translate"].setGeometry(50, 50, 600, 500)
    windows.overlay_windows["copy_translate"].dismiss()
    translator = windows.overlay_windows["main"]
    translator.setGeometry(300, 120, 700, 600)
    windows.reader_window.setGeometry(100, 200, 700, 450)
    if state == "collapsed":
        translator.collapse_to_minibar()
    elif state == "closed":
        translator.dismiss()

    QTimer.singleShot(0, app.exit_app)
    app.run()

    settings = config_service.get_settings()
    assert settings.overlay_window_geometry == [300, 120, 700, 600]
    assert settings.reader_window_geometry == [100, 200, 700, 450]
