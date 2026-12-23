"""
Small always-on-top bar that stands in for a collapsed overlay window.

Python sets identity (objectName) and sizes; the look lives in style.qss.
"""

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from .widget_factory import create_widget, make_icon_from_spec

_ASSETS_BASE = Path(__file__).parent.parent / "assets"

MINIBAR_WINDOW_CONFIG = {
    'fixed_height': 28,
    'minimum_width': 190,
    'layout_margins': (10, 0, 4, 0),
    'layout_spacing': 2,
}

MINIBAR_WIDGET_CONFIG = {
    'expand': {
        'object_name': "expandBtnMini",
        'size': (22, 22),
        'icon_size': (18, 16),
        'icon': {'icon': "fa5s.expand-alt", 'color': "black"},
        'tooltip': "Expand",
    },
    'close': {
        'object_name': "closeBtnMini",
        'size': (22, 22),
        'icon_size': (20, 16),
        'icon': {'icon': "fa5s.times", 'color': "black"},
        'tooltip': "Close",
    },
    'title': {
        'object_name': "titleLabelMini",
        'font': ("Arial", 10, QFont.Weight.Bold),
    },
}


class MiniBarOverlay(QWidget):
    """Frameless bar with a title, expand and close buttons; can be dragged by any point."""

    def __init__(self, title: str, on_expand: Callable[[], None], on_close: Callable[[], None]):
        super().__init__()
        self._on_expand = on_expand

        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.FramelessWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setObjectName("MiniBarOverlay")
        self.setFixedHeight(MINIBAR_WINDOW_CONFIG['fixed_height'])
        self.setMinimumWidth(MINIBAR_WINDOW_CONFIG['minimum_width'])

        self.title_label, _ = create_widget({'minibar': MINIBAR_WIDGET_CONFIG}, 'minibar', 'title', QLabel, text=title)
        self.expand_btn = self._create_button('expand', on_expand)
        self.close_btn = self._create_button('close', on_close)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(*MINIBAR_WINDOW_CONFIG['layout_margins'])
        layout.setSpacing(MINIBAR_WINDOW_CONFIG['layout_spacing'])
        for widget in (self.title_label, self.expand_btn, self.close_btn):
            layout.addWidget(widget)

        self._dragging = False
        self._drag_offset = QPoint(0, 0)
        self.setMouseTracking(True)

    @staticmethod
    def _create_button(key: str, on_click: Callable[[], None]) -> QPushButton:
        button, config = create_widget({'minibar': MINIBAR_WIDGET_CONFIG}, 'minibar', key, QPushButton)
        button.setIcon(make_icon_from_spec(config['icon'], _ASSETS_BASE))
        button.clicked.connect(on_click)
        return button

    # --- Mouse events for dragging ---

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._dragging and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        """Double-click to expand the window."""
        if event.button() == Qt.MouseButton.LeftButton:
            self._on_expand()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)
