"""The hotkey field of the settings: records a combination and keeps the global hotkeys quiet meanwhile."""

from unittest.mock import call

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLineEdit, QVBoxLayout, QWidget

from whisperbridge.ui_qt import app as app_module
from whisperbridge.ui_qt.widgets.hotkey_edit import HotkeyEdit

ALL_MODIFIERS = (
    Qt.KeyboardModifier.ControlModifier
    | Qt.KeyboardModifier.AltModifier
    | Qt.KeyboardModifier.ShiftModifier
    | Qt.KeyboardModifier.MetaModifier
)


@pytest.fixture
def qt_app(mocker):
    return mocker.patch.object(app_module, "get_qt_app").return_value


@pytest.fixture
def form(qtbot, qt_app):
    """A window with a filled hotkey field and a neighbour that has the focus."""
    window = QWidget()
    qtbot.addWidget(window)
    window.neighbour, window.edit = QLineEdit(), HotkeyEdit()
    layout = QVBoxLayout(window)
    layout.addWidget(window.neighbour)
    layout.addWidget(window.edit)
    window.edit.setText("ctrl+shift+q")
    window.show()
    window.activateWindow()
    window.neighbour.setFocus()
    qtbot.waitUntil(window.neighbour.hasFocus)
    return window


def test_global_hotkeys_are_paused_while_the_field_has_the_focus(form, qt_app):
    set_paused = qt_app.services.hotkey_service.set_paused

    form.edit.setFocus()
    assert form.edit.text() == "<Press keys...>"
    assert set_paused.call_args_list == [call(True)]

    form.neighbour.setFocus()
    assert form.edit.text() == "ctrl+shift+q"
    assert set_paused.call_args_list == [call(True), call(False)]


def test_pressed_combination_is_recorded_and_ends_the_recording(form, qt_app):
    form.edit.setFocus()

    QTest.keyPress(form.edit, Qt.Key.Key_Alt, Qt.KeyboardModifier.ControlModifier)
    assert form.edit.text() == "ctrl+alt+..."

    QTest.keyClick(form.edit, Qt.Key.Key_W, ALL_MODIFIERS)
    assert form.edit.text() == "ctrl+alt+shift+win+w"
    assert not form.edit.hasFocus()
    assert qt_app.services.hotkey_service.set_paused.call_args_list == [call(True), call(False)]


def test_field_works_before_the_services_are_created(form, qt_app):
    qt_app.services = None

    form.edit.setFocus()
    form.neighbour.setFocus()

    assert form.edit.text() == "ctrl+shift+q"


@pytest.mark.parametrize(
    "key",
    [Qt.Key.Key_Escape, Qt.Key.Key_Backspace, Qt.Key.Key_Delete],
    ids=["escape", "backspace", "delete"],
)
def test_clear_keys_empty_the_field_and_resume_the_hotkeys(form, qt_app, key):
    form.edit.setFocus()

    QTest.keyClick(form.edit, key)

    assert form.edit.text() == ""
    assert not form.edit.hasFocus()
    assert qt_app.services.hotkey_service.set_paused.call_args_list == [call(True), call(False)]
