"""Settings of the translator window. Every change is saved at once, and the windows follow the saved settings."""

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QGroupBox, QHBoxLayout, QLabel, QPushButton, QSpinBox, QVBoxLayout, QWidget

from ..core.config import TRANSLATOR_FONT_SIZE_MAX, TRANSLATOR_FONT_SIZE_MIN
from ..services.config_service import config_service


def _bind(key: str, widget: QWidget, changed, set_value):
    """Show the setting in the widget and save every change. If saving fails, show the saved value again."""
    def show_saved():
        with QSignalBlocker(widget):
            set_value(getattr(config_service.get_settings(), key))

    def save(value):
        if not config_service.set_setting(key, value):
            show_saved()

    show_saved()
    changed.connect(save)


def _checkbox(key: str, text: str, tooltip: str) -> QCheckBox:
    checkbox = QCheckBox(text, toolTip=tooltip)
    _bind(key, checkbox, checkbox.toggled, checkbox.setChecked)
    return checkbox


class TranslatorSettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Translator Settings")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setMinimumWidth(320)

        self.compact_view_checkbox = _checkbox(
            "compact_view", "Compact view", "Hides labels and buttons for a more compact translator window"
        )
        self.autohide_buttons_checkbox = _checkbox(
            "overlay_side_buttons_autohide",
            "Hide right-side buttons (show on hover)",
            "In the compact view, the narrow buttons on the right appear only on hover",
        )
        self._update_autohide()
        # After the change is saved or taken back
        self.compact_view_checkbox.toggled.connect(self._update_autohide)

        self.translator_font_size_spinbox = QSpinBox(
            minimum=TRANSLATOR_FONT_SIZE_MIN,
            maximum=TRANSLATOR_FONT_SIZE_MAX,
            toolTip="Set the font size for both translator text fields",
        )
        self.translator_font_size_spinbox.setFixedWidth(64)
        _bind(
            "translator_font_size",
            self.translator_font_size_spinbox,
            self.translator_font_size_spinbox.valueChanged,
            self.translator_font_size_spinbox.setValue,
        )
        self.auto_copy_translated_checkbox = _checkbox(
            "auto_copy_translated_overlay",
            "Auto-copy translated text to clipboard",
            "Automatically copy translated text to clipboard after translation",
        )
        self.close_button = QPushButton("Close", objectName="translatorCloseButton")  # the name is for style.qss
        self.close_button.setFixedHeight(26)
        self.close_button.clicked.connect(self.close)

        font_size_row = QHBoxLayout()
        font_size_row.addWidget(QLabel("Text size:"))
        font_size_row.addWidget(self.translator_font_size_spinbox)
        font_size_row.addStretch()

        display_group = QGroupBox("Display Options")
        display_layout = QVBoxLayout(display_group)
        display_layout.addWidget(self.compact_view_checkbox)
        display_layout.addWidget(self.autohide_buttons_checkbox)
        display_layout.addLayout(font_size_row)

        clipboard_group = QGroupBox("Clipboard")
        QVBoxLayout(clipboard_group).addWidget(self.auto_copy_translated_checkbox)

        layout = QVBoxLayout(self)
        layout.addWidget(display_group)
        layout.addWidget(clipboard_group)
        layout.addWidget(self.close_button, alignment=Qt.AlignmentFlag.AlignRight)

    def _update_autohide(self):
        """The full view always shows the buttons."""
        self.autohide_buttons_checkbox.setEnabled(self.compact_view_checkbox.isChecked())
