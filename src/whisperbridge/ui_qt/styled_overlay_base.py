"""
Styled Overlay Base module for creating overlay window components.

Configuration Guidelines:
- All widget metadata should be centralized in CONFIG dictionaries.
- Use consistent naming: {COMPONENT_TYPE}_CONFIG.
- Shared widget factory [`src/whisperbridge/ui_qt/widget_factory.py`](src/whisperbridge/ui_qt/widget_factory.py:1) handles low-level creation.
- Python sets identity/state (objectName, properties); QSS handles visuals.
"""

from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from ..services.config_service import config_service
from .minibar_overlay import MiniBarOverlay
from .widget_factory import create_widget as _create_widget
from .widget_factory import make_icon_from_spec as _make_icon_from_spec


# Configuration dictionaries for UI components
WINDOW_CONFIG = {
    'minimum_size': (320, 200),
    'default_size': (540, 500),
    'root_layout_margins': (10, 7, 10, 10),
    'root_layout_spacing': 6,
    'content_layout_spacing': 6,
    'title_font': ("Arial", 11, QFont.Weight.Bold),
    'top_button_padding': {
        'top': 3,
        'right': 4,
        'bottom': 0,
        'left': 2,
    },
}

_ASSETS_BASE = Path(__file__).parent.parent / "assets"

# Single source of truth for window-control icon specs (top bar + footer close)
WINDOW_CONTROLS_ICONS = {
    'close': {'icon': 'fa5s.times', 'color': 'black'},
    'close_hover': {'icon': 'fa5s.times', 'color': 'white'},
    'settings': {'asset': 'gear-solid-full.svg'},
    'collapse': {'icon': 'fa5s.compress-alt', 'color': 'black'},
}

TOP_CONTROLS_CONFIG = {
    'title_label': {
        'object_name': 'overlayTitleLabel',
    },
    'settings_button': {
        'object_name': 'settingsBtnTop',
        'size': (22, 22),
        'icon': WINDOW_CONTROLS_ICONS['settings'],
        'icon_size': (16, 16),
        'tooltip': 'Settings'
    },
    'close_button': {
        'object_name': 'closeBtnTop',
        'size': (22, 22),
        'icon': WINDOW_CONTROLS_ICONS['close'],
        'icon_size': (20, 16),
        'tooltip': 'Close'
    },
    'collapse_button': {
        'object_name': 'collapseBtnTop',
        'size': (22, 22),
        'icon': WINDOW_CONTROLS_ICONS['collapse'],
        'icon_size': (20, 16),
        'tooltip': 'Collapse'
    }
}

RESIZE_CONFIG = {
    'margin': 8,
}


class StyledOverlayWindow(QWidget):
    """
    Base class for lightweight, stylized, frameless overlay windows with:
      - unified close/dismiss behavior
      - drag + edge-resize support
      - minibar collapse/restore support
      - top-right control buttons (collapse/close) + optional settings
      - consistent styling and margins

    Subclasses should:
      - call super().__init__()
      - use self.content_layout to place their specific UI
      - optionally call add_settings_button() to attach a settings button
    """

    GEOMETRY_SETTING = "overlay_window_geometry"

    def __init__(self, title: str = "Overlay"):
        super().__init__()

        # ----- Window configuration -----
        # Frameless, always-on-top, resizable
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.FramelessWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setObjectName("StyledOverlayWindow")
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.setMouseTracking(True)

        # Reasonable defaults, subclasses may adjust
        self.setMinimumSize(*WINDOW_CONFIG['minimum_size'])
        self.resize(*WINDOW_CONFIG['default_size'])

        # ----- Layout skeleton -----
        # Root vertical layout with default margins/spacings
        self._root_layout = QVBoxLayout(self)
        self._root_layout.setContentsMargins(*WINDOW_CONFIG['root_layout_margins'])
        self._root_layout.setSpacing(WINDOW_CONFIG['root_layout_spacing'])

        # Title (simple header label)
        self._title_label = self._create_top_label(title)
        self._title_label.setFont(QFont(*WINDOW_CONFIG['title_font']))
        self._root_layout.addWidget(self._title_label)

        # Content layout for subclasses to populate
        self.content_layout = QVBoxLayout()
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(WINDOW_CONFIG['content_layout_spacing'])
        self._root_layout.addLayout(self.content_layout)

        # ----- Top-right control buttons (settings is optional) -----
        self.settings_btn_top: Optional[QPushButton] = None
        self.collapse_btn_top: Optional[QPushButton] = None
        self.close_btn_top: Optional[QPushButton] = None
        self._create_default_top_buttons()

        # ----- Drag/Resize state -----
        self._dragging = False
        self._drag_start_pos = QPoint()

        self._resizing = False
        self._resize_start_pos = QPoint()
        self._resize_start_geometry = QRect()
        self._resize_mode: Optional[str] = None  # e.g., "right", "bottom-right", etc.

        # ----- Minibar integration -----
        self._minibar: Optional[MiniBarOverlay] = None

        # Restore geometry on initialization
        self.restore_geometry()

    # -------------------------------------------------------------------------
    # Public helpers
    # -------------------------------------------------------------------------

    def add_settings_button(self, on_click: Callable[[], None]) -> None:
        """Add a settings button to the top-right controls."""
        self.settings_btn_top = self._create_top_button('settings_button')
        self.settings_btn_top.setParent(self)
        self.settings_btn_top.clicked.connect(on_click)
        self._position_top_buttons()

    def show_window(self) -> None:
        """Show the window and bring it to front."""
        self.show()
        self.raise_()
        self.activateWindow()

    def restore_geometry(self) -> None:
        """Restore window geometry from settings."""
        geometry = getattr(config_service.get_settings(), self.GEOMETRY_SETTING)
        if geometry and len(geometry) == 4:
            self.setGeometry(QRect(*geometry))

    def capture_geometry(self) -> None:
        """Save the current window geometry if it changed."""
        geometry = list(self.geometry().getRect())
        if geometry != getattr(config_service.get_settings(), self.GEOMETRY_SETTING):
            config_service.set_setting(self.GEOMETRY_SETTING, geometry)

    # -------------------------------------------------------------------------
    # Default control buttons
    # -------------------------------------------------------------------------

    def _create_top_label(self, text: str) -> QLabel:
        """Create the window title label using configuration."""
        lbl, _cfg = _create_widget({'top': TOP_CONTROLS_CONFIG}, 'top', 'title_label', QLabel, text=text)
        return lbl

    def _create_top_button(self, key: str) -> QPushButton:
        """Create a top-bar control button using configuration."""
        btn, cfg = _create_widget({'top': TOP_CONTROLS_CONFIG}, 'top', key, QPushButton)
        if 'icon' in cfg:
            btn.setIcon(_make_icon_from_spec(cfg['icon'], _ASSETS_BASE))
        btn.style().unpolish(btn)
        btn.style().polish(btn)
        btn.update()
        return btn

    def _create_default_top_buttons(self) -> None:
        """Create collapse and close buttons in the top-right corner."""
        # Close button
        self.close_btn_top = self._create_top_button('close_button')
        self.close_btn_top.setParent(self)
        self.close_btn_top.clicked.connect(self.dismiss)

        # Collapse button (to the left of close)
        self.collapse_btn_top = self._create_top_button('collapse_button')
        self.collapse_btn_top.setParent(self)
        self.collapse_btn_top.clicked.connect(self.collapse_to_minibar)

        # Calculate initial positions
        self._position_top_buttons()

    def _position_top_buttons(self) -> None:
        """Position the top-right control buttons with padding."""
        padding = WINDOW_CONFIG['top_button_padding']
        buttons = [self.close_btn_top, self.collapse_btn_top, self.settings_btn_top]
        current_x = self.width() - padding['right']

        for button in buttons:
            if not button:
                continue
            size = button.size()
            current_x -= size.width()
            button.move(max(0, current_x), padding['top'])
            current_x -= padding['left']

    # -------------------------------------------------------------------------
    # Drag + edge-resize support (frameless)
    # -------------------------------------------------------------------------

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            # Determine resize mode on press to support immediate edge press
            pos = event.position().toPoint()
            mode = self._hit_test_resize(pos)
            if mode is not None:
                self._resize_mode = mode
                self._resizing = True
                self._resize_start_pos = event.globalPosition().toPoint()
                self._resize_start_geometry = self.geometry()
                self._update_cursor_for_mode(mode)
                event.accept()
                return
            # Otherwise start window drag
            self._dragging = True
            self._drag_start_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._dragging and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_start_pos)
            event.accept()
            return

        if self._resizing and event.buttons() & Qt.MouseButton.LeftButton:
            # Compute new geometry based on original geometry (immutable baseline)
            delta = event.globalPosition().toPoint() - self._resize_start_pos
            dx, dy = delta.x(), delta.y()

            s_geo = self._resize_start_geometry
            s_left, s_top, s_w, s_h = s_geo.left(), s_geo.top(), s_geo.width(), s_geo.height()
            min_w, min_h = self.minimumWidth(), self.minimumHeight()

            new_left, new_top, new_w, new_h = s_left, s_top, s_w, s_h
            mode = self._resize_mode or ""

            # Horizontal
            if "left" in mode:
                new_w = max(min_w, s_w - dx)
                new_left = s_left + (s_w - new_w)
            elif "right" in mode:
                new_w = max(min_w, s_w + dx)

            # Vertical
            if "top" in mode:
                new_h = max(min_h, s_h - dy)
                new_top = s_top + (s_h - new_h)
            elif "bottom" in mode:
                new_h = max(min_h, s_h + dy)

            self.setGeometry(QRect(new_left, new_top, new_w, new_h))
            event.accept()
            return

        # Update hover cursor/mode when not dragging/resizing
        pos = event.position().toPoint()
        mode = self._hit_test_resize(pos)
        self._resize_mode = mode
        self._update_cursor_for_mode(mode)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self._resizing = False
            self._resize_mode = None
            # Update cursor according to current hover position
            self._update_cursor_for_mode(self._hit_test_resize(event.position().toPoint()))
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        """Double-click to collapse to minibar."""
        if event.button() == Qt.MouseButton.LeftButton:
            self.collapse_to_minibar()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def _hit_test_resize(self, pos: QPoint) -> Optional[str]:
        r = self.rect()
        margin = RESIZE_CONFIG['margin']

        left = pos.x() <= margin
        right = pos.x() >= r.width() - margin
        top = pos.y() <= margin
        bottom = pos.y() >= r.height() - margin

        if left and bottom:
            return "bottom-left"
        if right and bottom:
            return "bottom-right"
        if left and top:
            return "top-left"
        if right and top:
            return "top-right"
        if left:
            return "left"
        if right:
            return "right"
        if top:
            return "top"
        if bottom:
            return "bottom"
        return None

    def _update_cursor_for_mode(self, mode: Optional[str]) -> None:
        if mode == "bottom-left":
            self.setCursor(Qt.SizeBDiagCursor)
        elif mode == "bottom-right":
            self.setCursor(Qt.SizeFDiagCursor)
        elif mode == "top-left":
            self.setCursor(Qt.SizeFDiagCursor)
        elif mode == "top-right":
            self.setCursor(Qt.SizeBDiagCursor)
        elif mode in ("left", "right"):
            self.setCursor(Qt.SizeHorCursor)
        elif mode in ("top", "bottom"):
            self.setCursor(Qt.SizeVerCursor)
        else:
            self.setCursor(Qt.ArrowCursor)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._position_top_buttons()

    # -------------------------------------------------------------------------
    # Minibar support
    # -------------------------------------------------------------------------

    def collapse_to_minibar(self) -> None:
        """Replace the window with a minibar at its top-right corner."""
        if self._minibar is None:
            self._minibar = MiniBarOverlay(
                self._title_label.text(), on_expand=self.restore_from_minibar, on_close=self.dismiss
            )
            self._minibar.adjustSize()

        self._minibar.move(self.x() + self.width() - self._minibar.width(), self.y())
        self._minibar.show()
        self._minibar.raise_()
        self._minibar.activateWindow()
        self.hide()

    def restore_from_minibar(self) -> None:
        """Show the window again with its top-right corner where the minibar is."""
        self.move(self._minibar.x() + self._minibar.width() - self.width(), self._minibar.y())
        self.show_window()

    def showEvent(self, event):
        """The window and its minibar are never visible together."""
        super().showEvent(event)
        if self._minibar:
            self._minibar.hide()

    def hideEvent(self, event):
        """Save the geometry whenever the window leaves the screen: at exit Qt hides it before our shutdown code runs."""
        super().hideEvent(event)
        self.capture_geometry()

    # -------------------------------------------------------------------------
    # Unified dismiss/close behavior
    # -------------------------------------------------------------------------

    def dismiss(self) -> None:
        """Hide the window together with its minibar."""
        if self._minibar:
            self._minibar.hide()
        self.hide()
