"""Unit tests for shared UI widget factory helpers.

Focus:
- apply_widget_config / create_widget apply common CONFIG keys reliably
- icon helper functions return QIcon objects without raising
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QComboBox, QLineEdit, QListView, QPushButton

from whisperbridge.ui_qt import widget_factory


def test_create_widget_applies_common_keys(qapp):
    """create_widget should apply common config keys to widgets (best-effort)."""
    config_maps = {
        "test": {
            "btn": {
                "object_name": "myButton",
                "text": "Click",
                "tooltip": "Help",
                "size": (40, 20),
                "icon_size": (16, 16),
            },
            "edit": {
                "object_name": "myEdit",
                "placeholder": "Type here",
            },
        }
    }

    btn, btn_cfg = widget_factory.create_widget(config_maps, "test", "btn", QPushButton)
    assert btn_cfg["object_name"] == "myButton"
    assert btn.objectName() == "myButton"
    assert btn.text() == "Click"
    assert btn.toolTip() == "Help"
    assert btn.size().width() == 40
    assert btn.size().height() == 20
    assert btn.iconSize().width() == 16
    assert btn.iconSize().height() == 16

    edit, edit_cfg = widget_factory.create_widget(config_maps, "test", "edit", QLineEdit)
    assert edit_cfg["object_name"] == "myEdit"
    assert edit.objectName() == "myEdit"
    assert edit.placeholderText() == "Type here"


def test_apply_custom_dropdown_style_sets_list_view(qapp):
    """apply_custom_dropdown_style should configure a frameless translucent popup view."""
    combo = QComboBox()
    original_view = combo.view()

    widget_factory.apply_custom_dropdown_style(combo)

    view = combo.view()
    assert isinstance(view, QListView)
    assert view is not original_view

    window_flags = view.window().windowFlags()
    assert window_flags & Qt.WindowType.Popup
    assert window_flags & Qt.WindowType.FramelessWindowHint
    assert window_flags & Qt.WindowType.NoDropShadowWindowHint
    assert view.window().testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)


def test_make_qta_icon_returns_qicon(qapp):
    """make_qta_icon should return a usable QIcon for a valid qtawesome spec."""
    icon = widget_factory.make_qta_icon({"icon": "fa5s.times", "color": "black"})
    assert isinstance(icon, QIcon)
    assert not icon.isNull()


def test_make_icon_from_spec_asset_returns_qicon(qapp):
    """make_icon_from_spec should return a QIcon for a PNG asset."""
    # Use absolute path to assets directory
    project_root = Path(__file__).parent.parent
    assets_base = project_root / "src" / "whisperbridge" / "assets"
    icon = widget_factory.make_icon_from_spec({"asset": "translation-icon.png"}, assets_base)
    assert isinstance(icon, QIcon)
    assert not icon.isNull()


def test_make_icon_from_spec_returns_null_icon_for_invalid_asset(qapp):
    """Missing image assets use the null-icon fallback."""
    assets_base = Path(__file__).parent.parent / "src" / "whisperbridge" / "assets"

    icon = widget_factory.make_icon_from_spec({"asset": "does-not-exist.png"}, assets_base)

    assert icon.isNull()


def test_make_qta_icon_returns_null_icon_for_invalid_spec(qapp):
    """Invalid qtawesome specifications use the null-icon fallback."""
    icon = widget_factory.make_qta_icon({"icon": "not-a-real-qtawesome-icon", "color": "black"})

    assert icon.isNull()
