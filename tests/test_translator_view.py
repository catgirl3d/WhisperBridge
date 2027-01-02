"""Observable presentation contract for the translator view component."""

from unittest.mock import Mock

import pytest
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QColor, QMouseEvent, QPalette
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication, QMessageBox, QVBoxLayout

from whisperbridge.core.api_manager.errors import APIError, APIErrorType
from whisperbridge.services.config_service import config_service
from whisperbridge.ui_qt.translator_view import TranslatorView
from whisperbridge.utils.language_utils import Language


@pytest.fixture
def view(qapp, qtbot):
    languages = [Language("en", "English", "en.png"), Language("ru", "Russian", "ru.png")]
    widget = TranslatorView(languages, [{"name": "Formal"}], parent=None)
    qtbot.addWidget(widget)
    return widget


def test_view_layout_owns_order_and_panel_stretch(view):
    layout = view.layout()
    assert isinstance(layout, QVBoxLayout)
    assert layout.contentsMargins().left() == 0
    assert layout.spacing() == 6
    assert [layout.itemAt(i).widget() or layout.itemAt(i).layout() for i in range(layout.count())] == [
        view.info_row, view.language_row, view.original_panel, view.translated_label, view.translated_panel, view.footer_widget
    ]
    assert layout.stretch(layout.indexOf(view.original_panel)) == 1
    assert layout.stretch(layout.indexOf(view.translated_panel)) == 1


def test_view_preserves_identity_and_dynamic_properties(view):
    assert view.original_text.objectName() == "textEdit"
    assert view.translated_text.objectName() == "textEdit"
    assert view.source_combo.objectName() == "sourceLanguageCombo"
    assert view.target_combo.objectName() == "targetLanguageCombo"
    assert view.translate_btn.property("role") == "translateButton"
    assert view.reader_mode_btn.property("role") == "readerButton"
    assert view.copy_original_btn.property("utility") is True


def test_translator_text_controls_override_dark_palette_text_color(qapp, qtbot):
    """Light-styled translator controls stay readable with a dark application palette."""
    from PySide6.QtWidgets import QCheckBox, QGroupBox

    from whisperbridge.services.theme_service import ThemeService

    previous_palette = qapp.palette()
    previous_stylesheet = qapp.styleSheet()
    config_service.set_setting("theme", "dark")

    try:
        theme_service = ThemeService(qapp)
        assert qapp.palette().color(QPalette.ColorRole.Window) == QColor(53, 53, 53)
        checkbox = QCheckBox("Auto-translate EN <-> RU")
        disabled_checkbox = QCheckBox("Disabled")
        disabled_checkbox.setEnabled(False)
        group_box = QGroupBox("Display Options")
        for widget in (checkbox, disabled_checkbox, group_box):
            qtbot.addWidget(widget)
        qapp.processEvents()

        assert checkbox.palette().color(QPalette.ColorRole.WindowText) == QColor("#111111")
        assert disabled_checkbox.palette().color(QPalette.ColorRole.WindowText) == QColor("#9e9e9e")
        assert group_box.palette().color(QPalette.ColorRole.WindowText) == QColor("#111111")

        config_service.set_setting("theme", "light")
        assert theme_service and qapp.palette().color(QPalette.ColorRole.Window) != QColor(53, 53, 53)
    finally:
        qapp.setStyleSheet(previous_stylesheet)
        qapp.setPalette(previous_palette)


def test_language_selection_blocks_signals_and_falls_back(view):
    changes = [QSignalSpy(combo.currentIndexChanged) for combo in (view.source_combo, view.target_combo)]

    for shown in (("en", "ru"), ("ru", "en")):
        view.set_language_selection(*shown)
        assert (view.source_combo.currentData(), view.target_combo.currentData()) == shown
    view.set_language_selection("unknown", "ru")
    assert (view.source_combo.currentData(), view.target_combo.currentData()) == ("en", "ru")

    assert [spy.size() for spy in changes] == [0, 0]


def test_style_refresh_preserves_selection_and_improve_fallback(view):
    view.style_combo.setCurrentText("Formal")
    view.refresh_styles([{"name": "Formal"}, {"name": "Casual"}])
    assert view.style_combo.currentText() == "Formal"
    view.refresh_styles([])
    assert view.style_combo.currentText() == "Improve"


def test_view_starts_in_translate_mode_and_reveals_style_controls(view):
    assert view.mode_combo.currentText() == "Translate"
    assert view.style_combo.isHidden()
    assert view.edit_styles_btn.isHidden()

    view.set_mode_visibility("Style", compact=False)
    assert not view.style_combo.isHidden()
    assert not view.edit_styles_btn.isHidden()


def test_panel_reconfiguration_does_not_duplicate_controls(view):
    for compact, autohide in ((False, False), (True, False), (True, True), (False, False)):
        view.configure(compact, autohide, 16)
    assert len(view.original_panel.buttons) == 3
    assert len(view.translated_panel.buttons) == 3
    assert view.original_panel.btn_row is not None
    assert view.original_panel.side_panel is None


def test_status_disabled_restore_and_provider_transitions(view):
    view.set_status("Error", "error")
    assert view.status_label.text() == "Error"
    assert view.status_label.property("status") == "error"
    view.set_translate_disabled("No key", False)
    assert view.translate_btn.property("logically_disabled") is True
    view.restore_translate(False)
    assert view.translate_btn.property("logically_disabled") is False
    view.set_style_mode_available(False)
    assert view.mode_combo.findText("Style") == -1
    view.set_style_mode_available(True)
    assert view.mode_combo.findText("Style") >= 0
    view.set_provider_badge("OpenAI", "openai")
    assert view.provider_badge.property("provider") == "openai"


@pytest.fixture
def overlay(qtbot):
    from whisperbridge.ui_qt.overlay_window import OverlayWindow

    window = OverlayWindow(Mock())
    qtbot.addWidget(window)
    return window


def test_overlay_content_has_only_view_and_top_controls_are_external(overlay):
    assert overlay.content_layout.count() == 1
    assert overlay.content_layout.itemAt(0).widget() is overlay.view
    assert overlay.view.parentWidget() is overlay
    assert overlay.close_btn_top.parentWidget() is overlay
    assert overlay.collapse_btn_top.parentWidget() is overlay
    assert overlay._title_label.text() == "Translator"


def _languages(window):
    return window.view.source_combo.currentData(), window.view.target_combo.currentData()


def test_language_swap_is_saved_and_shown_in_every_overlay(overlay, qtbot):
    """The windows for OCR, copy-translate and typing share one language choice."""
    from whisperbridge.ui_qt.overlay_window import OverlayWindow

    other = OverlayWindow(Mock())
    qtbot.addWidget(other)
    config_service.update_settings({"ui_source_language": "en", "ui_target_language": "ru"})
    assert _languages(overlay) == _languages(other) == ("en", "ru")

    overlay.view.swap_btn.click()

    settings = config_service.get_settings()
    assert (settings.ui_source_language, settings.ui_target_language) == ("ru", "en")
    assert _languages(overlay) == _languages(other) == ("ru", "en")


def test_languages_cannot_be_swapped_while_the_source_is_auto(overlay):
    config_service.update_settings({"ui_source_language": "auto", "ui_target_language": "ru"})
    assert not overlay.view.swap_btn.isEnabled()

    overlay.view.source_combo.setCurrentIndex(overlay.view.source_combo.findData("en"))
    assert overlay.view.swap_btn.isEnabled()

    overlay.view.source_combo.setCurrentIndex(overlay.view.source_combo.findData("auto"))
    assert not overlay.view.swap_btn.isEnabled()


def test_language_choice_returns_to_the_saved_one_when_saving_fails(overlay, mocker):
    config_service.update_settings({"ui_source_language": "en", "ui_target_language": "ru"})
    mocker.patch.object(config_service, "_write_file", side_effect=OSError("disk full"))

    overlay.view.target_combo.setCurrentIndex(overlay.view.target_combo.findData("de"))

    assert _languages(overlay) == ("en", "ru")


@pytest.mark.parametrize(
    ("provider", "key", "message"),
    [
        ("openai", None, "OpenAI API key is not configured"),
        ("deepl", "AQ." + "a" * 50, "DeepL API key format is invalid"),
    ],
)
def test_opened_overlay_says_what_is_wrong_with_the_api_key(overlay, provider, key, message):
    config_service.update_settings({"api_provider": provider, f"{provider}_api_key": key})

    overlay.show_overlay()

    assert overlay.view.status_label.text() == message
    assert overlay.view.translate_btn.property("logically_disabled") is True

    config_service.update_settings({"api_provider": "google", "google_api_key": "AQ." + "a" * 50})
    assert overlay.view.status_label.text() == ""
    assert overlay.view.translate_btn.property("logically_disabled") is False


def test_opened_overlay_demands_a_base_url_of_the_custom_provider(overlay):
    config_service.update_settings({
        "api_provider": "custom", "custom_api_key": "any-key", "custom_base_url": "", "custom_model": "my-model",
    })

    overlay.show_overlay()

    assert overlay.view.provider_badge.text() == "Custom"
    assert overlay.view.status_label.text() == "Custom Base URL is not configured"
    assert overlay.view.translate_btn.property("logically_disabled") is True

    config_service.update_settings({"custom_base_url": "https://api.example.test/v1"})
    assert overlay.view.status_label.text() == ""
    assert overlay.view.translate_btn.property("logically_disabled") is False


@pytest.mark.parametrize(
    ("provider", "key", "label"),
    [
        ("openai", "sk-" + "a" * 48, "OpenAI"),
        ("google", "AQ." + "a" * 50, "Google"),
        ("custom", "any-key", "Custom"),
    ],
)
def test_llm_provider_without_a_model_is_not_ready(overlay, provider, key, label):
    config_service.update_settings({
        "api_provider": provider, f"{provider}_api_key": key, f"{provider}_model": "",
        "custom_base_url": "https://api.example.test/v1",
    })

    overlay.show_overlay()

    assert overlay.view.status_label.text() == f"{label} model is not selected"
    assert overlay.view.translate_btn.property("logically_disabled") is True

    config_service.update_settings({f"{provider}_model": "my-model"})
    assert overlay.view.status_label.text() == ""
    assert overlay.view.translate_btn.property("logically_disabled") is False


def test_status_of_another_origin_is_kept_while_the_api_is_ready(overlay):
    config_service.update_settings({"api_provider": "openai", "openai_api_key": "sk-" + "a" * 48})
    overlay.show_overlay()
    overlay.view.set_status("The API key was rejected by the server", "error")

    config_service.update_settings({"openai_api_key": "sk-" + "b" * 48})

    assert overlay.view.status_label.text() == "The API key was rejected by the server"


def test_window_and_its_minibar_are_never_visible_together(overlay):
    overlay.show_overlay()
    overlay.collapse_to_minibar()
    minibar = overlay._minibar
    assert (overlay.isVisible(), minibar.isVisible()) == (False, True)
    assert minibar.title_label.text() == "Translator"

    overlay.show_overlay()
    assert (overlay.isVisible(), minibar.isVisible()) == (True, False)

    overlay.collapse_to_minibar()
    minibar.move(300, 200)
    minibar.expand_btn.click()
    assert (overlay.isVisible(), minibar.isVisible()) == (True, False)
    assert (overlay.x() + overlay.width(), overlay.y()) == (300 + minibar.width(), 200)

    overlay.collapse_to_minibar()
    minibar.close_btn.click()
    assert (overlay.isVisible(), minibar.isVisible()) == (False, False)


def test_escape_in_the_text_field_hides_the_window(overlay, qtbot):
    overlay.show_overlay()

    qtbot.keyClick(overlay.view.original_text, Qt.Key.Key_Escape)

    assert not overlay.isVisible()


def test_copy_and_clear_buttons_work_on_their_own_field(overlay, mocker):
    copy = mocker.patch("whisperbridge.ui_qt.overlay_window.pyperclip.copy")
    view = overlay.view
    overlay.show_overlay("hello", "привет")

    view.copy_original_btn.click()
    view.copy_translated_btn.click()
    assert copy.call_args_list == [mocker.call("hello"), mocker.call("привет")]

    view.clear_original_btn.click()
    assert (view.original_text.toPlainText(), view.translated_text.toPlainText()) == ("", "привет")
    view.clear_translated_btn.click()
    assert view.translated_text.toPlainText() == ""


def test_provider_menu_switches_the_provider(overlay):
    (deepl,) = [action for action in overlay.view.provider_badge.menu().actions() if action.text() == "DeepL"]

    deepl.trigger()

    assert config_service.get_settings().api_provider == "deepl"
    assert overlay.view.provider_badge.text() == "DeepL"


def test_auto_swap_checkbox_is_saved_and_reveals_the_languages(overlay):
    config_service.update_settings({"auto_swap_en_ru": True})
    overlay.show_overlay()
    assert not overlay.view.source_combo.isVisible()

    overlay.view.auto_swap_checkbox.click()

    assert config_service.get_settings().auto_swap_en_ru is False
    assert overlay.view.source_combo.isVisible()


def test_languages_stay_in_place_when_the_view_is_switched(overlay):
    config_service.update_settings({"auto_swap_en_ru": False, "compact_view": False})
    overlay.show_overlay()
    view = overlay.view
    before = view.width() - view.target_combo.geometry().right()

    config_service.update_settings({"compact_view": True})
    view.layout().activate()

    assert view.original_label.isHidden()
    assert view.width() - view.target_combo.geometry().right() == before


@pytest.mark.parametrize(
    ("error_type", "status", "boxed"),
    [
        (APIErrorType.QUOTA_EXCEEDED, "Quota exceeded", False),
        (APIErrorType.RATE_LIMIT, "Rate limit exceeded", False),
        (APIErrorType.TIMEOUT, "Request timed out", False),
        (APIErrorType.NETWORK, "Network error", False),
        (APIErrorType.SERVER_ERROR, "Server error", False),
        (APIErrorType.UNKNOWN, "Failed", True),
    ],
)
def test_api_error_is_shown_as_a_short_status(overlay, error_type, status, boxed):
    config_service.update_settings({"openai_api_key": "sk-" + "a" * 48})

    overlay.show_overlay("hello", "", error=APIError(error_type, "details"))

    assert overlay.view.status_label.text() == status
    boxes = overlay.findChildren(QMessageBox)
    if not boxed:
        assert boxes == []
    else:
        (box,) = boxes
        assert box.text() == "details"
        assert box.isVisible()
        box.close()


def test_missing_api_key_is_named_instead_of_the_error(overlay):
    config_service.update_settings({"api_provider": "openai", "openai_api_key": None})

    overlay.show_overlay("hello", "", error=APIError(APIErrorType.UNKNOWN, "details"))

    assert overlay.view.status_label.text() == "OpenAI API key is not configured"
    assert overlay.findChildren(QMessageBox) == []


def test_next_result_closes_the_error_of_the_previous_one(overlay, qtbot):
    config_service.update_settings({"openai_api_key": "sk-" + "a" * 48})
    overlay.show_overlay("hello", "", error=APIError(APIErrorType.UNKNOWN, "details"))

    overlay.show_overlay("hello", "привет")

    qtbot.waitUntil(lambda: overlay.findChildren(QMessageBox) == [], timeout=1000)
    assert overlay.view.status_label.text() == "Completed"


def test_status_of_a_shown_result_with_a_key(overlay):
    config_service.update_settings({"api_provider": "openai", "openai_api_key": "sk-" + "a" * 48})

    overlay.show_overlay("hello", "  ")
    assert overlay.view.status_label.text() == "Model returned empty response"

    overlay.show_overlay("hello", "привет")
    assert overlay.view.status_label.text() == "Completed"


@pytest.mark.parametrize("hide", ["dismiss", "collapse_to_minibar"])
def test_reopened_window_is_as_it_was_left(overlay, hide):
    config_service.update_settings({"api_provider": "openai", "openai_api_key": "sk-" + "a" * 48})
    overlay.show_overlay("hello", "привет")
    overlay.view.original_text.insertPlainText(" again")
    getattr(overlay, hide)()

    overlay.show_overlay()

    texts = overlay.view.original_text.toPlainText(), overlay.view.translated_text.toPlainText()
    assert (*texts, overlay.view.status_label.text()) == ("hello again", "привет", "Completed")


def test_failed_recognition_replaces_the_previous_result(overlay):
    config_service.update_settings({"api_provider": "openai", "openai_api_key": "sk-" + "a" * 48})
    overlay.show_overlay("hello", "привет")

    overlay.show_overlay("", "", APIError(APIErrorType.TIMEOUT, "details"))

    assert (overlay.view.original_text.toPlainText(), overlay.view.translated_text.toPlainText()) == ("", "")


def _mouse(window, kind, position, button=Qt.MouseButton.LeftButton):
    """Send a mouse event with the button held; position is in screen coordinates."""
    event = QMouseEvent(kind, window.mapFromGlobal(position), position, button, button, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(window, event)


def _drag(window, start, by):
    start = window.mapToGlobal(start)
    _mouse(window, QEvent.Type.MouseButtonPress, start)
    _mouse(window, QEvent.Type.MouseMove, start + by)
    _mouse(window, QEvent.Type.MouseButtonRelease, start + by)


def test_window_can_be_dragged_resized_and_opens_where_it_was_closed(overlay, qtbot):
    from whisperbridge.ui_qt.overlay_window import OverlayWindow

    overlay.show_overlay()
    overlay.setGeometry(100, 80, 700, 600)

    _drag(overlay, QPoint(200, 15), QPoint(30, 20))
    assert overlay.geometry().getRect() == (130, 100, 700, 600)

    _drag(overlay, QPoint(699, 599), QPoint(40, 10))
    assert overlay.geometry().getRect() == (130, 100, 740, 610)

    _drag(overlay, QPoint(0, 300), QPoint(-25, 0))
    assert overlay.geometry().getRect() == (105, 100, 765, 610)

    overlay.dismiss()
    reopened = OverlayWindow(Mock())
    qtbot.addWidget(reopened)
    assert reopened.geometry().getRect() == (105, 100, 765, 610)


def test_minibar_can_be_dragged_and_expands_on_double_click(overlay, qtbot):
    overlay.show_overlay()
    overlay.collapse_to_minibar()
    minibar = overlay._minibar
    before = minibar.pos()

    _drag(minibar, QPoint(20, 10), QPoint(-15, 25))
    assert minibar.pos() == before + QPoint(-15, 25)

    qtbot.mouseDClick(minibar, Qt.MouseButton.LeftButton, pos=QPoint(20, 10))
    assert (overlay.isVisible(), minibar.isVisible()) == (True, False)


def test_reader_font_buttons_stay_within_limits(qtbot):
    from whisperbridge.ui_qt.reader_window import ReaderWindow

    reader = ReaderWindow()
    qtbot.addWidget(reader)

    reader.increase_font_btn.click()
    assert reader.text_display.font().pointSize() == 16

    for _ in range(20):
        reader.increase_font_btn.click()
    assert reader.text_display.font().pointSize() == 32

    for _ in range(20):
        reader.decrease_font_btn.click()
    assert reader.text_display.font().pointSize() == 8
