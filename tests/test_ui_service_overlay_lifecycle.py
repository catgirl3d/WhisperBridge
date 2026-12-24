"""UIService windows: showing, hiding and what happens when that fails."""

import threading

import pytest
from PySide6.QtWidgets import QSystemTrayIcon

from whisperbridge.core.api_manager.errors import APIError, APIErrorType
from whisperbridge.services import ui_service
from whisperbridge.services.config_service import config_service
from whisperbridge.ui_qt.tray import TrayManager


def test_toggle_overlay_shows_and_hides_the_same_window(ui):
    ui.toggle_overlay()
    overlay = ui.overlay_windows["main"]
    assert overlay.isVisible()

    ui.toggle_overlay()
    assert not overlay.isVisible()

    ui.toggle_overlay()
    assert overlay.isVisible()
    assert ui.overlay_windows == {"main": overlay}


def test_failed_action_is_logged_with_a_traceback_and_shown_to_the_user(ui, mocker, loguru_caplog):
    mocker.patch.object(ui_service, "OverlayWindow", side_effect=RuntimeError("no {fonts}"))

    ui.toggle_overlay()

    ui.notifier.error.assert_called_once_with("Something went wrong: no {fonts}")
    assert "UIService.toggle_overlay failed" in loguru_caplog.text
    assert "Traceback" in loguru_caplog.text


def test_call_from_a_background_thread_is_blocked(ui, mocker, loguru_caplog):
    mocker.patch.object(ui_service, "OverlayWindow")  # a real window made outside the main thread hangs Qt
    thread = threading.Thread(target=ui.toggle_overlay)
    thread.start()
    thread.join()

    assert ui.overlay_windows == {}
    assert "background thread" in loguru_caplog.text


@pytest.mark.parametrize(
    ("translated", "auto_copy", "copied"),
    [("перевод", True, ["перевод"]), ("перевод", False, []), ("", True, [])],  # copying "" wipes the clipboard
)
def test_copy_translate_shows_the_result_and_copies_it_if_asked(ui, mocker, translated, auto_copy, copied):
    copy = mocker.patch.object(ui_service.pyperclip, "copy")
    config_service.update_settings({"auto_copy_translated": auto_copy})

    ui.handle_copy_translate("selected text", translated)

    view = ui.overlay_windows["copy_translate"].view
    assert (view.original_text.toPlainText(), view.translated_text.toPlainText()) == ("selected text", translated)
    assert [call.args[0] for call in copy.call_args_list] == copied


def test_cut_off_copy_translate_is_shown_but_not_copied(ui, mocker):
    copy = mocker.patch.object(ui_service.pyperclip, "copy")
    config_service.update_settings({"auto_copy_translated": True, "openai_api_key": "sk-" + "a" * 48})

    ui.handle_copy_translate("selected text", "half", APIError(APIErrorType.CUT_OFF, "details"))

    view = ui.overlay_windows["copy_translate"].view
    assert view.translated_text.toPlainText() == "half"
    assert view.status_label.text() == "Answer cut off"
    copy.assert_not_called()


def test_reader_window_shows_the_translation(ui):
    ui.show_overlay_window("hello", "привет", "main")

    ui.overlay_windows["main"].view.reader_mode_btn.click()

    assert ui.reader_window.isVisible()
    assert ui.reader_window.text_display.toPlainText() == "привет"


def test_shutdown_closes_the_windows(ui):
    ui.show_overlay_window("hello", "привет", "main")
    overlay = ui.overlay_windows["main"]

    ui.shutdown_ui()

    ui.tray_manager.dispose.assert_called_once_with()
    assert not overlay.isVisible()
    assert ui.overlay_windows == {}


def test_translator_and_reader_restore_their_own_saved_geometry(ui):
    assert config_service.update_settings({
        "overlay_window_geometry": [10, 20, 600, 400],
        "reader_window_geometry": [100, 200, 700, 450],
    })

    ui.show_overlay_window("hello", "привет", "main")
    ui.show_reader_window("привет")

    assert ui.overlay_windows["main"].geometry().getRect() == (10, 20, 600, 400)
    assert ui.reader_window.geometry().getRect() == (100, 200, 700, 450)


def test_dismissing_windows_saves_geometry_to_separate_settings(ui):
    ui.show_overlay_window("hello", "привет", "main")
    overlay = ui.overlay_windows["main"]
    overlay.setGeometry(10, 20, 600, 400)
    overlay.dismiss()

    ui.show_reader_window("привет")
    reader = ui.reader_window
    reader.setGeometry(100, 200, 700, 450)
    reader.dismiss()

    settings = config_service.get_settings()
    assert settings.overlay_window_geometry == [10, 20, 600, 400]
    assert settings.reader_window_geometry == [100, 200, 700, 450]


def test_shutdown_saves_geometry_of_open_windows(ui):
    ui.show_overlay_window("hello", "привет", "main")
    ui.overlay_windows["main"].setGeometry(15, 25, 610, 410)
    ui.show_reader_window("привет")
    ui.reader_window.setGeometry(120, 220, 710, 460)

    ui.shutdown_ui()

    settings = config_service.get_settings()
    assert settings.overlay_window_geometry == [15, 25, 610, 410]
    assert settings.reader_window_geometry == [120, 220, 710, 460]


@pytest.fixture
def tray(qtbot, mocker):
    mocker.patch.object(QSystemTrayIcon, "show")
    calls = []

    manager = TrayManager(
        on_toggle_overlay=lambda: calls.append("toggle"),
        on_open_settings=lambda: calls.append("settings"),
        on_exit_app=lambda: calls.append("exit"),
        on_activate_ocr=lambda: calls.append("ocr"),
    )
    manager.calls = calls
    return manager


def test_double_click_on_the_tray_icon_toggles_the_window_once(tray):
    """Windows reports a double click as Trigger followed by DoubleClick."""
    tray.tray_icon.activated.emit(QSystemTrayIcon.ActivationReason.Trigger)
    tray.tray_icon.activated.emit(QSystemTrayIcon.ActivationReason.DoubleClick)

    assert tray.calls == ["toggle"]


def test_tray_menu_calls_its_callbacks(tray):
    actions = [action for action in tray.tray_menu.actions() if not action.isSeparator()]
    assert [action.text() for action in actions] == ["Translator Window", "Activate OCR", "Settings", "Exit"]

    for action in actions:
        action.trigger()

    assert tray.calls == ["toggle", "ocr", "settings", "exit"]
