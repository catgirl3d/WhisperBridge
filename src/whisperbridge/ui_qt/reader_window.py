"""
Reader window implementation for Qt-based UI.

Configuration Guidelines:
- All widget metadata should be centralized in CONFIG dictionaries.
- Use consistent naming: {COMPONENT_TYPE}_CONFIG.
- Shared widget factory [`src/whisperbridge/ui_qt/widget_factory.py`](src/whisperbridge/ui_qt/widget_factory.py:1) handles low-level creation.
- Python sets identity/state (objectName, properties); QSS handles visuals.

Key Principles:
1. Centralized Configuration: All metadata in CONFIG dictionaries at class level.
2. Explicit Mapping: Use explicit role/key mappings, not dynamic key generation.
3. Shared Factory: Use `widget_factory` helpers to deduplicate common setup logic.
4. Stable Identity: Always set `objectName` for QSS and tests.
5. Separation of Concerns: Visual appearance lives exclusively in QSS.
"""

from loguru import logger
from PySide6.QtCore import QSize
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QHBoxLayout,
    QPushButton,
    QTextEdit,
    QSizePolicy,
)

from .styled_overlay_base import StyledOverlayWindow
from .widget_factory import create_widget as _create_widget
from .widget_factory import make_qta_icon as _wf_make_qta_icon

# Configuration dictionaries for UI components
READER_WINDOW_CONFIG = {
    'minimum_size': (500, 400),
    'default_font_size': 14,
    'font_family': "Arial",
    'font_size_min': 8,
    'font_size_max': 32,
    'font_size_step': 2,
    'text_display_padding': "10px",
}

READER_BUTTON_CONFIG = {
    'font_controls': {
        'size': (32, 32),
        'icon_size': (16, 16),
        'icon_color': "black",
    },
    'decrease': {
        'icon': "fa5s.minus",
        'tooltip': "Decrease font size",
        'object_name': "decreaseFontBtn",
    },
    'increase': {
        'icon': "fa5s.plus",
        'tooltip': "Increase font size",
        'object_name': "increaseFontBtn",
    },
}

# Configuration for label widgets
READER_LABEL_CONFIG = {
    'text_display': {
        'object_name': 'readerTextDisplay',
        'placeholder': "Translated text will appear here...",
    }
}


class ReaderWindow(StyledOverlayWindow):
    """Reader window for displaying translated text in a comfortable reading format."""

    GEOMETRY_SETTING = "reader_window_geometry"

    def __init__(self):
        """Initialize the reader window."""
        super().__init__(title="Reader")
        self._current_font_size = READER_WINDOW_CONFIG['default_font_size']
        self._init_ui()
        logger.debug("ReaderWindow initialized")

    def _init_ui(self):
        """Initialize the main UI widgets."""
        # Text display area
        self.text_display, _ = _create_widget({'label': READER_LABEL_CONFIG}, 'label', 'text_display', QTextEdit)
        self.text_display.setReadOnly(True)
        self.text_display.setAcceptRichText(False)
        self.text_display.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.text_display.setFont(QFont(READER_WINDOW_CONFIG['font_family'], self._current_font_size))

        # Font size control buttons
        self.decrease_font_btn = self._create_font_button("decrease")
        self.increase_font_btn = self._create_font_button("increase")

        # Connect button signals
        self.decrease_font_btn.clicked.connect(self._decrease_font_size)
        self.increase_font_btn.clicked.connect(self._increase_font_size)

        # Layout for font controls
        font_controls_layout = QHBoxLayout()
        font_controls_layout.addStretch()
        font_controls_layout.addWidget(self.decrease_font_btn)
        font_controls_layout.addWidget(self.increase_font_btn)
        font_controls_layout.addStretch()

        # Assemble layout
        self.content_layout.addWidget(self.text_display, 1)
        self.content_layout.addLayout(font_controls_layout)

        # Set minimum size for comfortable reading
        self.setMinimumSize(*READER_WINDOW_CONFIG['minimum_size'])

    def _create_font_button(self, key: str) -> QPushButton:
        """Create a font size button; the size and icon color are common to both."""
        button, config = _create_widget({"button": READER_BUTTON_CONFIG}, "button", key, QPushButton)
        common = READER_BUTTON_CONFIG["font_controls"]
        button.setIcon(_wf_make_qta_icon({"icon": config["icon"], "color": common["icon_color"]}))
        button.setFixedSize(*common["size"])
        button.setIconSize(QSize(*common["icon_size"]))
        return button

    def _decrease_font_size(self):
        """Decrease the font size of the text display."""
        if self._current_font_size > READER_WINDOW_CONFIG['font_size_min']:
            self._current_font_size -= READER_WINDOW_CONFIG['font_size_step']
            self._update_font_size()
            logger.debug(f"Font size decreased to {self._current_font_size}")

    def _increase_font_size(self):
        """Increase the font size of the text display."""
        if self._current_font_size < READER_WINDOW_CONFIG['font_size_max']:
            self._current_font_size += READER_WINDOW_CONFIG['font_size_step']
            self._update_font_size()
            logger.debug(f"Font size increased to {self._current_font_size}")

    def _update_font_size(self):
        """Update the font size of the text display."""
        font = self.text_display.font()
        font.setPointSize(self._current_font_size)
        self.text_display.setFont(font)

    def show_text(self, text: str):
        """Display the provided text in the reader window."""
        self.text_display.setPlainText(text)
        self.show_window()
        logger.debug("Reader window shown with text")
