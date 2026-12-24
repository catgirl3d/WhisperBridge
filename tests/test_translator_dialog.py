"""Behaviour of the translator settings dialog, through the real ConfigService and translator windows."""

from unittest.mock import Mock

import pytest
from PySide6.QtWidgets import QCheckBox, QSpinBox

from whisperbridge.services.config_service import ConfigService, config_service
from whisperbridge.ui_qt.overlay_window import OverlayWindow
from whisperbridge.ui_qt.translator_settings_dialog import TranslatorSettingsDialog

CHECKBOX = (QCheckBox.isChecked, lambda widget, value: widget.click())
SPINBOX = (QSpinBox.value, QSpinBox.setValue)
# setting key, widget of the dialog, how to read and change it, old value, new value
CONTROLS = [
    ("compact_view", "compact_view_checkbox", *CHECKBOX, False, True),
    ("overlay_side_buttons_autohide", "autohide_buttons_checkbox", *CHECKBOX, True, False),
    ("translator_font_size", "translator_font_size_spinbox", *SPINBOX, 14, 20),
    ("auto_copy_translated_overlay", "auto_copy_translated_checkbox", *CHECKBOX, True, False),
]
each_control = pytest.mark.parametrize("key, name, read, change, old, new", CONTROLS, ids=[row[0] for row in CONTROLS])


@pytest.fixture
def open_dialog(qtbot):
    def open_with(settings):
        assert config_service.update_settings(settings)
        dialog = TranslatorSettingsDialog()
        qtbot.addWidget(dialog)
        return dialog

    return open_with


@pytest.mark.parametrize("shown_key", [row[0] for row in CONTROLS])
def test_each_setting_is_shown_in_its_own_control(open_dialog, shown_key):
    others = {"compact_view": False, "overlay_side_buttons_autohide": False, "translator_font_size": 9,
              "auto_copy_translated_overlay": False}
    expected = {**others, shown_key: 20 if shown_key == "translator_font_size" else True}

    dialog = open_dialog(expected)

    assert {key: read(getattr(dialog, name)) for key, name, read, *_ in CONTROLS} == expected


@each_control
def test_each_change_is_saved_and_nothing_else_changes(open_dialog, key, name, read, change, old, new):
    dialog = open_dialog({"compact_view": True, key: old})
    before = config_service.get_settings().model_dump()

    change(getattr(dialog, name), new)

    assert config_service.get_settings().model_dump() == {**before, key: new}
    assert ConfigService().get_settings().model_dump() == {**before, key: new}  # as read from the disk


@each_control
def test_each_control_returns_to_the_saved_value_if_saving_fails(open_dialog, mocker, key, name, read, change, old, new):
    dialog = open_dialog({"compact_view": True, key: old})
    before = config_service.get_settings().model_dump()
    write = mocker.patch.object(config_service, "_write_file", side_effect=OSError("disk full"))

    change(getattr(dialog, name), new)

    write.assert_called_once()
    assert read(getattr(dialog, name)) == old
    assert config_service.get_settings().model_dump() == before


def test_buttons_can_be_hidden_only_in_the_compact_view(open_dialog, mocker):
    dialog = open_dialog({"compact_view": False, "overlay_side_buttons_autohide": True})
    autohide = dialog.autohide_buttons_checkbox
    assert (autohide.isEnabled(), autohide.isChecked()) == (False, True)

    dialog.compact_view_checkbox.click()
    assert (autohide.isEnabled(), autohide.isChecked()) == (True, True)
    dialog.compact_view_checkbox.click()
    assert not autohide.isEnabled()

    mocker.patch.object(config_service, "_write_file", side_effect=OSError("disk full"))
    dialog.compact_view_checkbox.click()  # returns to the full view
    assert not autohide.isEnabled()


def test_view_settings_show_at_once_in_every_translator_window(qtbot):
    assert config_service.update_settings(
        {"compact_view": False, "overlay_side_buttons_autohide": False, "translator_font_size": 14}
    )
    windows = [OverlayWindow(Mock()), OverlayWindow(Mock())]
    for window in windows:
        qtbot.addWidget(window)
    windows[0]._open_translator_settings()
    dialog = windows[0]._translator_settings_dialog

    def seen(window):
        view = window.view
        return (view.original_label.isHidden(), view.copy_original_btn.isHidden(), view.original_text.font().pointSize())

    assert [seen(window) for window in windows] == [(False, False, 14)] * 2
    dialog.compact_view_checkbox.click()
    assert [seen(window) for window in windows] == [(True, False, 14)] * 2
    dialog.autohide_buttons_checkbox.click()
    assert [seen(window) for window in windows] == [(True, True, 14)] * 2
    dialog.translator_font_size_spinbox.setValue(20)
    assert [seen(window) for window in windows] == [(True, True, 20)] * 2


def test_close_closes_the_dialog_and_the_settings_button_opens_a_new_one(qtbot):
    window = OverlayWindow(Mock())
    qtbot.addWidget(window)
    window.settings_btn_top.click()
    first = window._translator_settings_dialog
    assert first.isVisible()

    first.close_button.click()
    assert not first.isVisible()
    qtbot.waitUntil(lambda: window._translator_settings_dialog is None, timeout=1000)  # deleted after closing
    window.settings_btn_top.click()

    second = window._translator_settings_dialog
    assert second is not first
    assert second.isVisible()
