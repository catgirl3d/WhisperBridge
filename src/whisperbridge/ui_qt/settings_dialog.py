"""
Settings Dialog for WhisperBridge Qt UI.

Provides a comprehensive settings interface with tabs for different configuration categories.

Key Principles:
1. Centralized Configuration: All styles in CONFIG dictionaries at class level
2. Explicit Mapping: Use explicit widget-to-config mappings, not dynamic key generation
3. Unified Factory: Single _create_widget_from_config method for all widgets
4. ObjectName Usage: Set objectName for all testable/stylable widgets
5. Separation of Concerns: Python handles logic, QSS handles appearance
"""
import sys
from html import escape
from pathlib import Path
from typing import Any, Dict, Optional, Union
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QWidget,
    QLabel,
    QLineEdit,
    QComboBox,
    QSpinBox,
    QPushButton,
    QCheckBox,
    QTextEdit,
    QTableWidget,
    QToolButton,
    QGroupBox,
    QTabWidget,
    QFormLayout,
    QMessageBox,
    QTableWidgetItem,
    QHeaderView,
)
from PySide6.QtCore import QTimer

from ..services.config_service import config_service, SettingsObserver
from ..core.api_manager import get_api_manager
from ..core.config import (
    validate_api_key_format,
    requires_model_selection,
    supports_stylist,
    BUILD_OCR_ENABLED,
    API_TIMEOUT_MAX,
    API_TIMEOUT_MIN,
    OPENAI_REASONING_EFFORT_OPTIONS,
)
from ..core.provider_catalog import get_supported_provider_values
from loguru import logger
from ..core.updater import RELEASES_PAGE
from ..core.version import __version__
from .workers import ApiTestWorker, ModelListWorker, UpdateCheckWorker, UpdateDownloadWorker
from ..utils.help_texts import HELP_TEXTS

from .widget_factory import create_widget
from .widgets.hotkey_edit import HotkeyEdit


OPENAI_REASONING_EFFORT_LABELS = {
    'not_set': 'No override (model default)',
    'none': 'none',
    'minimal': 'minimal',
    'low': 'low',
    'medium': 'medium',
    'high': 'high',
    'xhigh': 'xhigh',
}


SETTINGS_WIDGET_CONFIG = {
    'apiProviderCombo': {
        'object_name': 'apiProviderCombo',
        'items': get_supported_provider_values()
    },
    'openaiApiKeyEdit': {
        'object_name': 'openaiApiKeyEdit',
        'placeholder': '',
        'echo_mode': 'password',
        'visible': False
    },
    'googleApiKeyEdit': {
        'object_name': 'googleApiKeyEdit',
        'placeholder': '',
        'echo_mode': 'password',
        'visible': False
    },
    'deeplApiKeyEdit': {
        'object_name': 'deeplApiKeyEdit',
        'placeholder': '',
        'echo_mode': 'password',
        'visible': False
    },
    'apiKeyLabel': {
        'object_name': 'apiKeyLabel'
    },
    'modelLabel': {
        'object_name': 'modelLabel'
    },
    'openaiVisionModelLabel': {
        'object_name': 'openaiVisionModelLabel'
    },
    'googleVisionModelLabel': {
        'object_name': 'googleVisionModelLabel'
    },
    'deeplPlanLabel': {
        'object_name': 'deeplPlanLabel'
    },
    'apiDeleteButton': {
        'object_name': 'apiDeleteButton',
        'text': 'Delete'
    },
    'apiTestButton': {
        'object_name': 'apiTestButton',
        'text': 'Test API'
    },
    'modelCombo': {
        'object_name': 'modelCombo',
        'editable': True
    },
    'openaiReasoningEffortCombo': {
        'object_name': 'openaiReasoningEffortCombo',
        'items': [OPENAI_REASONING_EFFORT_LABELS[value] for value in OPENAI_REASONING_EFFORT_OPTIONS],
        'item_data': OPENAI_REASONING_EFFORT_OPTIONS,
    },
    'openaiReasoningEffortLabel': {
        'object_name': 'openaiReasoningEffortLabel'
    },
    'apiTimeoutSpin': {
        'object_name': 'apiTimeoutSpin',
        'range': (API_TIMEOUT_MIN, API_TIMEOUT_MAX)
    },
    'openaiVisionModelCombo': {
        'object_name': 'openaiVisionModelCombo',
        'editable': True
    },
    'googleVisionModelEdit': {
        'object_name': 'googleVisionModelEdit',
        'placeholder': 'e.g., gemini-pro-vision'
    },
    'deeplPlanCombo': {
        'object_name': 'deeplPlanCombo',
        'items': ['free', 'pro'],
        'visible': False
    },
    'autoSwapCheck': {
        'object_name': 'autoSwapCheck',
        'text': 'Auto-swap EN ↔ RU'
    },
    'systemPromptEdit': {
        'object_name': 'systemPromptEdit',
        'placeholder': 'Enter the system prompt for the translation model.'
    },
    'ocrLlmPromptEdit': {
        'object_name': 'ocrLlmPromptEdit',
        'placeholder': 'Enter the prompt for LLM-based OCR.'
    },
    'quickTranslateHotkeyEdit': {
        'object_name': 'quickTranslateHotkeyEdit'
    },
    'translateHotkeyEdit': {
        'object_name': 'translateHotkeyEdit'
    },
    'copyTranslateHotkeyEdit': {
        'object_name': 'copyTranslateHotkeyEdit'
    },
    'autoCopyTranslatedCheck': {
        'object_name': 'autoCopyTranslatedCheck',
        'text': 'Automatically copy translated text to clipboard (hotkey mode)'
    },
    'clipboardPollTimeoutSpin': {
        'object_name': 'clipboardPollTimeoutSpin',
        'range': (500, 10000),
        'single_step': 100
    },
    # 'themeCombo': {
    #     'object_name': 'themeCombo',
    #     'items': ['dark', 'light', 'system']
    # },
    'logLevelCombo': {
        'object_name': 'logLevelCombo',
        'items': ['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL']
    },
    'showNotificationsCheck': {
        'object_name': 'showNotificationsCheck',
        'text': 'Show notifications'
    },
    'textStylistTable': {
        'object_name': 'textStylistTable',
        'columns': 2,
        'headers': ['Name', 'Prompt']
    },
    'addStyleButton': {
        'object_name': 'addStyleButton',
        'text': 'Add'
    },
    'deleteStyleButton': {
        'object_name': 'deleteStyleButton',
        'text': 'Delete Selected'
    },
    'resetStyleButton': {
        'object_name': 'resetStyleButton',
        'text': 'Reset to Defaults'
    },
    'versionLabel': {
        'object_name': 'versionLabel'
    },
    'updateButton': {
        'object_name': 'updateButton',
        'text': 'Check for updates'
    },
    'hotkeysHelpLabel': {
        'object_name': 'hotkeysHelpLabel',
        'text': 'Use format like \'ctrl+shift+t\' or \'alt+f1\''
    },
    'saveButton': {
        'object_name': 'save_button',
        'text': 'Save'
    },
    'cancelButton': {
        'object_name': 'cancelButton',
        'text': 'Cancel'
    },
    'hintLabel': {
        'object_name': 'hintLabel'
    },
    'hintButton': {
        'object_name': 'hintButton'
    },
    'tabWidget': {
        'object_name': 'tabWidget'
    },
    'containerWidget': {
        'object_name': 'containerWidget'
    },
    'apiProviderGroup': {
        'object_name': 'apiProviderGroup',
        'title': 'API Provider'
    },
    'apiKeyWidget': {
        'object_name': 'apiKeyWidget'
    },
    'modelSettingsGroup': {
        'object_name': 'modelSettingsGroup',
        'title': 'Model Settings'
    },
    'systemPromptGroup': {
        'object_name': 'systemPromptGroup',
        'title': 'System Prompt'
    },
    'ocrConfigGroup': {
        'object_name': 'ocrConfigGroup',
        'title': 'OCR Configuration'
    },
    'hotkeyConfigGroup': {
        'object_name': 'hotkeyConfigGroup',
        'title': 'Hotkey Configuration'
    },
    'copyTranslateOptionsGroup': {
        'object_name': 'copyTranslateOptionsGroup',
        'title': 'Copy-Translate Options'
    },
    'uiGroup': {
        'object_name': 'uiGroup',
        'title': 'User Interface'
    },
    'textStylistPresetsGroup': {
        'object_name': 'textStylistPresetsGroup',
        'title': 'Text Stylist Presets'
    },
    'apiTab': {
        'object_name': 'apiTab'
    },
    'translationTab': {
        'object_name': 'translationTab'
    },
    'ocrTab': {
        'object_name': 'ocrTab'
    },
    'hotkeysTab': {
        'object_name': 'hotkeysTab'
    },
    'generalTab': {
        'object_name': 'generalTab'
    },
    'stylistTab': {
        'object_name': 'stylistTab'
    },
}

_SETTINGS_MAPS = {"settings": SETTINGS_WIDGET_CONFIG}


class SettingsDialog(QDialog, SettingsObserver):
    """Settings dialog with tabbed interface for configuration.

    Save contract: ``_form_baseline`` is the source of truth for diff-based
    saving. It is snapshotted only in ``_load_settings`` (after the form is
    filled) and must never be refreshed anywhere else.
    """

    MODEL_PLACEHOLDERS = {
        "No API key configured",
        "No models available",
        "Translation Engine",
        "Invalid API key format",
        "Failed to retrieve models list",
        "Loading models..."
    }

    def __init__(self, app, parent=None):
        """Initialize the settings dialog.

        Args:
            app: The main QtApp instance.
            parent: Parent widget
        """
        super().__init__(parent)
        self.app = app
        self.setWindowTitle("WhisperBridge Settings")
        self.setModal(False)  # Non-modal dialog
        self.resize(500, 600)

        # Initialize current settings first from config service
        self.current_settings = config_service.get_settings()
        # Model values auto-selected at load time (not user changes)
        self._loaded_model_defaults: Dict[str, str] = {}

        # Apply proper color scheme for visibility
        # self._apply_proper_colors()  # Commented out to use stylesheet instead
        self._apply_stylesheet()

        # Create main layout
        layout = QVBoxLayout(self)

        # Create tab widget
        self.tab_widget = self._create_widget("tabWidget", QTabWidget)
        layout.addWidget(self.tab_widget)

        # Create tabs
        self._create_general_tab()
        self._create_api_tab()
        self._create_translation_tab()
        if BUILD_OCR_ENABLED:
            self._create_ocr_tab()
        self._create_hotkeys_tab()
        self._create_stylist_tab()

        # Connect vision model visibility signals
        self.api_provider_combo.currentTextChanged.connect(self._update_vision_model_visibility)
        # Connect all API key fields to vision model visibility update
        for edit in self.api_key_edits.values():
            edit.textChanged.connect(self._update_vision_model_visibility)
        
        # Debounce API key input to auto-load models
        self.api_key_debounce_timer = QTimer(self)
        self.api_key_debounce_timer.setSingleShot(True)
        self.api_key_debounce_timer.setInterval(500)  # 500ms delay
        self.api_key_debounce_timer.timeout.connect(self._load_models_from_key_input)
        # Connect debounce timer to all API key fields
        for edit in self.api_key_edits.values():
            edit.textChanged.connect(self.api_key_debounce_timer.start)

        # Generation counter guarding against stale async model list results
        self._models_load_generation = 0

        # Create buttons
        self._create_buttons(layout)

        # Initialize the settings map
        self._init_settings_map()

        # Register as config service observer
        config_service.add_observer(self)

        # Load current values
        self._load_settings()

        # Update Stylist tab visibility based on initial provider
        self._update_stylist_tab_visibility()

        # Update vision model visibility based on initial provider and API key
        self._update_vision_model_visibility()

    def dismiss(self):
        """Dismiss the settings dialog by hiding it."""
        self.hide()

    def select_tab_by_title(self, title: str) -> bool:
        """Select a tab by its visible title.

        Keeps the current tab when the title is unknown or the tab is hidden.
        Returns True only when the tab was found and selected.
        """
        for i in range(self.tab_widget.count()):
            if self.tab_widget.tabText(i) == title:
                if not self.tab_widget.isTabVisible(i):
                    logger.warning(f"Tab '{title}' exists but is hidden; keeping current tab")
                    return False
                self.tab_widget.setCurrentIndex(i)
                return True
        logger.warning(f"Tab '{title}' not found; keeping current tab")
        return False

    def _init_settings_map(self):
        """Initialize the map between settings and widgets."""
        self.settings_map = {
            "api_provider": (self.api_provider_combo, "currentText", "setCurrentText"),
            "api_timeout": (self.api_timeout_spin, "value", "setValue"),
            "openai_reasoning_effort": (
                self.openai_reasoning_effort_combo,
                lambda widget: widget.currentData() or "not_set",
                self._set_reasoning_effort_combo,
            ),
            "deepl_plan": (self.deepl_plan_combo, "currentText", "setCurrentText"),
            "auto_swap_en_ru": (self.ocr_auto_swap_checkbox, "isChecked", "setChecked"),
            "system_prompt": (self.system_prompt_edit, "toPlainText", "setPlainText"),
            "openai_vision_model": (self.openai_vision_model_combo, "currentText", "setCurrentText"),
            "google_vision_model": (self.google_vision_model_edit, "text", "setText"),
            "translate_hotkey": (self.translate_hotkey_edit, "text", "setText"),
            "quick_translate_hotkey": (self.quick_translate_hotkey_edit, "text", "setText"),
            "copy_translate_hotkey": (self.copy_translate_hotkey_edit, "text", "setText"),
            "auto_copy_translated": (self.auto_copy_translated_check, "isChecked", "setChecked"),
            "clipboard_poll_timeout_ms": (self.clipboard_poll_timeout_spin, "value", "setValue"),
            # "theme": (self.theme_combo, "currentText", "setCurrentText"),  # Temporarily disabled
            "log_level": (self.log_level_combo, "currentText", "setCurrentText"),
            "show_notifications": (self.show_notifications_check, "isChecked", "setChecked"),
        }

        # OCR-specific mappings only exist when OCR UI is present
        if BUILD_OCR_ENABLED and hasattr(self, "ocr_llm_prompt_edit"):
            self.settings_map["ocr_llm_prompt"] = (self.ocr_llm_prompt_edit, "toPlainText", "setPlainText")

    @staticmethod
    def _set_reasoning_effort_combo(widget, value) -> None:
        """Restore a valid reasoning option even when persisted data is stale."""
        index = widget.findData(value)
        if index < 0:
            index = widget.findData("not_set")
        if index < 0 and widget.count() > 0:
            index = 0
        widget.setCurrentIndex(index)

    def _apply_stylesheet(self):
        """Apply the main stylesheet"""
        # Load the main stylesheet
        style_path = Path(__file__).resolve().parent.parent / "assets" / "style.qss"
        with open(style_path, 'r', encoding='utf-8') as f:
            stylesheet = f.read()

        # Replace assets_path placeholder with actual path
        assets_path = (Path(__file__).resolve().parent.parent / "assets").as_posix()
        stylesheet = stylesheet.replace("{assets_path}", assets_path)

        self.setStyleSheet(stylesheet)

    def _create_widget(self, key: str, widget_class: type, **kwargs):
        """Create a widget from SETTINGS_WIDGET_CONFIG via the shared widget factory."""
        widget, _ = create_widget(_SETTINGS_MAPS, "settings", key, widget_class, **kwargs)
        return widget

    def _create_hint_label(self, text_or_widget: Union[str, QLabel], help_key: str) -> QWidget:
        """Create a label widget with hint button for form rows.

        Args:
            text_or_widget: Either a string (creates new QLabel) or existing QLabel widget
            help_key: Key in HELP_TEXTS dictionary

        Returns:
            QWidget containing label and hint button
        """
        from PySide6.QtCore import QPoint

        container = self._create_widget("containerWidget", QWidget)
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)

        if isinstance(text_or_widget, str):
            label = self._create_widget("hintLabel", QLabel)
            label.setText(text_or_widget)
        else:
            label = text_or_widget

        layout.addWidget(label)

        hint_button = self._create_widget("hintButton", QToolButton)
        hint_button.setText("?")
        hint_button.setAutoRaise(True)
        hint_button.setToolTip(HELP_TEXTS.get(help_key, {}).get("tooltip", ""))

        def show_detailed_hint():
            detailed = HELP_TEXTS.get(help_key, {}).get("detailed", "")
            if detailed:
                from PySide6.QtWidgets import QToolTip
                pos = hint_button.mapToGlobal(QPoint(0, hint_button.height()))
                QToolTip.showText(pos, detailed, hint_button)

        hint_button.clicked.connect(show_detailed_hint)
        layout.addWidget(hint_button)

        return container


    def _create_api_tab(self):
        """Create API settings tab."""
        tab = self._create_widget("apiTab", QWidget)
        layout = QVBoxLayout(tab)

        # API Provider
        provider_group = self._create_widget("apiProviderGroup", QGroupBox)
        provider_layout = QFormLayout(provider_group)

        self.api_provider_combo = self._create_widget("apiProviderCombo", QComboBox)
        self.api_provider_combo.currentTextChanged.connect(self._on_provider_changed)
        provider_layout.addRow(self._create_hint_label("Provider:", "api.provider"), self.api_provider_combo)

        # API Key fields (one for each provider)
        self.api_key_label = self._create_widget("apiKeyLabel", QLabel)
        self.api_key_label_container = self._create_hint_label(self.api_key_label, "api.key")

        # Create separate QLineEdit for each provider
        self.api_key_edits = {}
        self.api_key_edits["openai"] = self._create_widget("openaiApiKeyEdit", QLineEdit)
        self.api_key_edits["google"] = self._create_widget("googleApiKeyEdit", QLineEdit)
        self.api_key_edits["deepl"] = self._create_widget("deeplApiKeyEdit", QLineEdit)

        self.delete_api_key_button = self._create_widget("apiDeleteButton", QPushButton)
        self.delete_api_key_button.clicked.connect(self._on_delete_api_key)

        self.test_api_button = self._create_widget("apiTestButton", QPushButton)
        self.test_api_button.clicked.connect(self._on_test_api)

        key_layout = QHBoxLayout()
        key_layout.setContentsMargins(0, 0, 0, 0)
        # Add all provider key fields to the layout
        for provider, edit in self.api_key_edits.items():
            key_layout.addWidget(edit)
        key_layout.addWidget(self.delete_api_key_button)
        self.api_key_widget = self._create_widget("apiKeyWidget", QWidget)
        self.api_key_widget.setLayout(key_layout)

        provider_layout.addRow(self.api_key_label_container, self.api_key_widget)
        provider_layout.addRow(self.test_api_button)

        layout.addWidget(provider_group)

        # Model and Timeout
        model_group = self._create_widget("modelSettingsGroup", QGroupBox)
        model_layout = QFormLayout(model_group)

        self.model_label = self._create_widget("modelLabel", QLabel)
        self.model_label.setText("Model:")
        self.model_label_container = self._create_hint_label(self.model_label, "api.model")
        self.model_combo = self._create_widget("modelCombo", QComboBox)
        model_layout.addRow(self.model_label_container, self.model_combo)

        self.openai_reasoning_effort_label = self._create_widget("openaiReasoningEffortLabel", QLabel)
        self.openai_reasoning_effort_label.setText("Reasoning Effort:")
        self.openai_reasoning_effort_label_container = self._create_hint_label(
            self.openai_reasoning_effort_label,
            "api.reasoning_effort",
        )
        self.openai_reasoning_effort_combo = self._create_widget("openaiReasoningEffortCombo", QComboBox)
        model_layout.addRow(self.openai_reasoning_effort_label_container, self.openai_reasoning_effort_combo)

        # Don't load models here - they will be loaded in _load_settings
        logger.debug("Skipping model loading in _create_api_tab - will load in _load_settings")

        self.api_timeout_spin = self._create_widget("apiTimeoutSpin", QSpinBox)
        model_layout.addRow(self._create_hint_label("Timeout (seconds):", "api.timeout"), self.api_timeout_spin)

        # Vision model fields
        self.openai_vision_model_label = self._create_widget("openaiVisionModelLabel", QLabel)
        self.openai_vision_model_label.setText("OpenAI Vision Model:")
        self.openai_vision_model_label_container = self._create_hint_label(self.openai_vision_model_label, "api.vision_model_openai")
        self.openai_vision_model_combo = self._create_widget("openaiVisionModelCombo", QComboBox)
        model_layout.addRow(self.openai_vision_model_label_container, self.openai_vision_model_combo)

        self.google_vision_model_label = self._create_widget("googleVisionModelLabel", QLabel)
        self.google_vision_model_label.setText("Google Vision Model:")
        self.google_vision_model_label_container = self._create_hint_label(self.google_vision_model_label, "api.vision_model_google")
        self.google_vision_model_edit = self._create_widget("googleVisionModelEdit", QLineEdit)
        model_layout.addRow(self.google_vision_model_label_container, self.google_vision_model_edit)

        # DeepL plan selection (controls endpoint free/pro) - visible only for DeepL
        self.deepl_plan_label = self._create_widget("deeplPlanLabel", QLabel)
        self.deepl_plan_label.setText("DeepL Plan:")
        self.deepl_plan_label_container = self._create_hint_label(self.deepl_plan_label, "api.deepl_plan")
        self.deepl_plan_combo = self._create_widget("deeplPlanCombo", QComboBox)
        self.deepl_plan_combo.setToolTip(HELP_TEXTS.get("api.deepl_plan", {}).get("tooltip", ""))
        self.deepl_plan_label_container.setVisible(False)
        self.deepl_plan_combo.setVisible(False)
        model_layout.addRow(self.deepl_plan_label_container, self.deepl_plan_combo)

        layout.addWidget(model_group)

        layout.addStretch()

        self.tab_widget.addTab(tab, "API")


    def _create_translation_tab(self):
        """Create translation settings tab."""
        tab = self._create_widget("translationTab", QWidget)
        layout = QVBoxLayout(tab)

        # Translation options: Auto-swap and System Prompt
        # Auto-swap checkbox (EN <-> RU)
        self.ocr_auto_swap_checkbox = self._create_widget("autoSwapCheck", QCheckBox)
        self.ocr_auto_swap_checkbox.setToolTip(HELP_TEXTS.get("translation.auto_swap", {}).get("tooltip", ""))
        layout.addWidget(self.ocr_auto_swap_checkbox)

        # System Prompt
        prompt_group = self._create_widget("systemPromptGroup", QGroupBox)
        prompt_layout = QVBoxLayout(prompt_group)
        self.system_prompt_edit = self._create_widget("systemPromptEdit", QTextEdit)
        self.system_prompt_edit.setAcceptRichText(False)
        prompt_layout.addWidget(self._create_hint_label("System Prompt:", "translation.system_prompt"))
        prompt_layout.addWidget(self.system_prompt_edit)
        layout.addWidget(prompt_group)
        layout.addStretch()

        self.tab_widget.addTab(tab, "Translation")

    def _create_ocr_tab(self):
        """Create OCR settings tab."""
        tab = self._create_widget("ocrTab", QWidget)
        layout = QVBoxLayout(tab)

        # OCR settings
        ocr_group = self._create_widget("ocrConfigGroup", QGroupBox)
        ocr_layout = QFormLayout(ocr_group)

        # LLM OCR Prompt
        self.ocr_llm_prompt_edit = self._create_widget("ocrLlmPromptEdit", QTextEdit)
        self.ocr_llm_prompt_edit.setAcceptRichText(False)
        ocr_layout.addRow(self._create_hint_label("LLM OCR Prompt:", "ocr.llm_prompt"), self.ocr_llm_prompt_edit)

        layout.addWidget(ocr_group)
        layout.addStretch()

        self._ocr_tab = tab
        self.tab_widget.addTab(tab, "OCR")

    def _create_hotkeys_tab(self):
        """Create hotkeys settings tab."""
        tab = self._create_widget("hotkeysTab", QWidget)
        layout = QVBoxLayout(tab)

        # Hotkey settings group
        hotkey_group = self._create_widget("hotkeyConfigGroup", QGroupBox)
        hotkey_layout = QFormLayout(hotkey_group)

        self.quick_translate_hotkey_edit = self._create_widget("quickTranslateHotkeyEdit", HotkeyEdit)
        hotkey_layout.addRow(self._create_hint_label("Show Translator Window:", "hotkeys.show_translator"), self.quick_translate_hotkey_edit)

        self.translate_hotkey_edit = self._create_widget("translateHotkeyEdit", HotkeyEdit)
        hotkey_layout.addRow(self._create_hint_label("Capture screen region (OCR):", "hotkeys.capture_screen"), self.translate_hotkey_edit)

        self.copy_translate_hotkey_edit = self._create_widget("copyTranslateHotkeyEdit", HotkeyEdit)
        hotkey_layout.addRow(self._create_hint_label("Copy→Translate Hotkey:", "hotkeys.copy_translate"), self.copy_translate_hotkey_edit)

        layout.addWidget(hotkey_group)

        # Help text
        help_label = self._create_widget("hotkeysHelpLabel", QLabel)
        layout.addWidget(help_label)

        # Copy-translate options in a separate group box
        copy_group = self._create_widget("copyTranslateOptionsGroup", QGroupBox)
        copy_layout = QFormLayout(copy_group)

        # Automatically copy translated text to clipboard (hotkey mode)
        self.auto_copy_translated_check = self._create_widget("autoCopyTranslatedCheck", QCheckBox)
        self.auto_copy_translated_check.setToolTip(HELP_TEXTS.get("hotkeys.auto_copy_hotkey", {}).get("tooltip", ""))
        copy_layout.addRow(self.auto_copy_translated_check)

        # Clipboard polling timeout (ms)
        self.clipboard_poll_timeout_spin = self._create_widget("clipboardPollTimeoutSpin", QSpinBox)
        copy_layout.addRow("Clipboard polling timeout (ms):", self.clipboard_poll_timeout_spin)
        layout.addWidget(copy_group)

        layout.addStretch()

        self.tab_widget.addTab(tab, "Hotkeys")

    def _create_general_tab(self):
        """Create general settings tab."""
        tab = self._create_widget("generalTab", QWidget)
        layout = QVBoxLayout(tab)

        # UI settings
        ui_group = self._create_widget("uiGroup", QGroupBox)
        ui_layout = QFormLayout(ui_group)

        # Theme selection (support system option as well) - Temporarily disabled
        # self.theme_combo = self._create_widget("themeCombo", QComboBox)
        # ui_layout.addRow(self._create_hint_label("Theme:", "general.theme"), self.theme_combo)

        # Log level selection (exposed to users so they can change verbosity)
        self.log_level_combo = self._create_widget("logLevelCombo", QComboBox)
        ui_layout.addRow(self._create_hint_label("Log level:", "general.log_level"), self.log_level_combo)

        self.show_notifications_check = self._create_widget("showNotificationsCheck", QCheckBox)
        ui_layout.addRow(self.show_notifications_check)

        version_value = self._create_widget("versionLabel", QLabel)
        version_value.setText(__version__)
        self.update_button = self._create_widget("updateButton", QPushButton)
        self.update_button.clicked.connect(self._on_check_updates)
        if not getattr(sys, "frozen", False):
            self.update_button.hide()  # Only the packaged exe can update itself
        version_row = QHBoxLayout()
        version_row.addWidget(version_value)
        version_row.addStretch()
        version_row.addWidget(self.update_button)
        ui_layout.addRow("Version:", version_row)

        layout.addWidget(ui_group)
        layout.addStretch()

        self.tab_widget.addTab(tab, "General")

    def _set_update_button_busy(self, text: str):
        self.update_button.setEnabled(False)
        self.update_button.setText(text)

    def _reset_update_button(self):
        self.update_button.setEnabled(True)
        self.update_button.setText("Check for updates")

    def _show_update_error(self, error_message: str):
        QMessageBox.warning(
            self,
            "Update Failed",
            f'{escape(error_message)}<br><br>You can <a href="{RELEASES_PAGE}">download the new version manually</a>.',
        )

    def _on_check_updates(self):
        self._set_update_button_busy("Checking...")
        self.app.create_and_run_worker(UpdateCheckWorker(), self._on_update_checked)

    def _on_update_checked(self, update, error_message: str):
        self._reset_update_button()
        if error_message:
            self._show_update_error(error_message)
        elif update is None:
            QMessageBox.information(self, "Updates", "You have the latest version.")
        elif QMessageBox.question(
            self, "Update Available", f"Version {update.version} is available. Download it and restart WhisperBridge?"
        ) == QMessageBox.StandardButton.Yes:
            self._set_update_button_busy("Downloading...")
            self.app.create_and_run_worker(UpdateDownloadWorker(update), self._on_update_downloaded)

    def _on_update_downloaded(self, success: bool, error_message: str):
        if success:
            self.app.restart_for_update()
            return
        self._reset_update_button()
        self._show_update_error(error_message)

    def _create_stylist_tab(self):
        """Create Text Stylist presets management tab."""
        tab = self._create_widget("stylistTab", QWidget)
        layout = QVBoxLayout(tab)

        group = self._create_widget("textStylistPresetsGroup", QGroupBox)
        gl = QVBoxLayout(group)

        # Table with two columns: Name, Prompt
        self.styles_table = self._create_widget("textStylistTable", QTableWidget)
        header = self.styles_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.styles_table.setWordWrap(True)
        self.styles_table.setSelectionBehavior(self.styles_table.SelectionBehavior.SelectRows)
        self.styles_table.setSelectionMode(self.styles_table.SelectionMode.ExtendedSelection)
        self.styles_table.setEditTriggers(self.styles_table.EditTrigger.AllEditTriggers)

        gl.addWidget(self.styles_table)

        # Buttons row
        btn_row = QHBoxLayout()
        self.add_style_btn = self._create_widget("addStyleButton", QPushButton)
        self.del_style_btn = self._create_widget("deleteStyleButton", QPushButton)
        self.reset_style_btn = self._create_widget("resetStyleButton", QPushButton)

        self.add_style_btn.clicked.connect(self._on_add_style)
        self.del_style_btn.clicked.connect(self._on_delete_selected_styles)
        self.reset_style_btn.clicked.connect(self._on_reset_styles_defaults)

        btn_row.addWidget(self.add_style_btn)
        btn_row.addWidget(self.del_style_btn)
        btn_row.addStretch()
        btn_row.addWidget(self.reset_style_btn)

        gl.addLayout(btn_row)
        layout.addWidget(group)
        layout.addStretch()

        self.tab_widget.addTab(tab, "Stylist")
        self._stylist_tab = tab

    def _populate_styles_table(self, styles):
        """Populate styles_table with the given styles list."""
        try:
            self.styles_table.setRowCount(0)
            for s in styles:
                name = ""
                prompt = ""
                if isinstance(s, dict):
                    name = (s.get("name") or "").strip()
                    prompt = (s.get("prompt") or "").strip()
                else:
                    # Fallback if stored differently
                    name = str(s).strip()
                    prompt = ""
                row = self.styles_table.rowCount()
                self.styles_table.insertRow(row)
                self.styles_table.setItem(row, 0, QTableWidgetItem(name))
                self.styles_table.setItem(row, 1, QTableWidgetItem(prompt))
        except Exception as e:
            logger.error(f"Failed to populate styles table: {e}")

    def _load_text_styles(self, settings):
        """Populate styles_table from settings.text_styles."""
        if not hasattr(self, "styles_table"):
            return
        try:
            styles = getattr(settings, "text_styles", []) or []
            if not isinstance(styles, list):
                styles = []
            self._populate_styles_table(styles)
        except Exception as e:
            logger.error(f"Failed to load styles into table: {e}")

    def _collect_text_styles_from_ui(self) -> list:
        """Collect styles from the table as a list of dicts."""
        styles = []
        try:
            rows = self.styles_table.rowCount() if hasattr(self, "styles_table") else 0
            for r in range(rows):
                name_item = self.styles_table.item(r, 0)
                prompt_item = self.styles_table.item(r, 1)
                name = (name_item.text() if name_item else "").strip()
                prompt = (prompt_item.text() if prompt_item else "").strip()
                if name and prompt:
                    styles.append({"name": name, "prompt": prompt})
        except Exception as e:
            logger.error(f"Failed to collect styles from UI: {e}")
        return styles

    def _on_add_style(self):
        """Add an empty style row for inline editing."""
        try:
            row = self.styles_table.rowCount()
            self.styles_table.insertRow(row)
            self.styles_table.setItem(row, 0, QTableWidgetItem("New Style"))
            self.styles_table.setItem(row, 1, QTableWidgetItem("Describe how to rewrite the text. Only return the rewritten text."))
            # Focus first cell for convenience
            self.styles_table.setCurrentCell(row, 0)
            item = self.styles_table.item(row, 0)
            if item:
                self.styles_table.editItem(item)
        except Exception as e:
            logger.error(f"Failed to add style row: {e}")

    def _on_delete_selected_styles(self):
        """Delete selected style rows."""
        try:
            selected = sorted({idx.row() for idx in self.styles_table.selectedIndexes()}, reverse=True)
            if not selected:
                return
            for r in selected:
                self.styles_table.removeRow(r)
        except Exception as e:
            logger.error(f"Failed to delete selected styles: {e}")

    def _on_reset_styles_defaults(self):
        """Reset styles to application defaults."""
        try:
            default_styles = []
            try:
                default_styles = type(config_service.get_settings())().text_styles
            except Exception:
                from ..core.config import Settings as _S
                default_styles = _S().text_styles

            self._populate_styles_table(default_styles or [])
        except Exception as e:
            logger.error(f"Failed to reset styles to defaults: {e}")

    def _create_buttons(self, layout):
        """Create dialog buttons."""
        button_layout = QHBoxLayout()

        self.save_button = self._create_widget("saveButton", QPushButton)
        self.save_button.clicked.connect(self._on_save)
        button_layout.addWidget(self.save_button)

        self.cancel_button = self._create_widget("cancelButton", QPushButton)
        self.cancel_button.clicked.connect(self.reject)
        button_layout.addWidget(self.cancel_button)

        layout.addLayout(button_layout)

    def _get_current_provider(self) -> str:
        """Gets the current provider name, normalized."""
        return self.api_provider_combo.currentText().strip().lower()

    def _set_model_ui_visibility(self, visible: bool):
        """Set the visibility and enablement of model selection UI elements."""
        try:
            if hasattr(self, "model_label_container") and self.model_label_container:
                self.model_label_container.setVisible(visible)
            self.model_combo.setVisible(visible)
            self.model_combo.setEnabled(visible)
        except Exception as e:
            logger.debug(f"Failed to set model UI visibility: {e}")

    def _update_control_visibility(self, control_type: str):
        """Generic method to update visibility of provider-dependent controls."""
        provider = self._get_current_provider()

        if control_type == "stylist":
            stylist_tab_index = self.tab_widget.indexOf(self._stylist_tab) if hasattr(self, '_stylist_tab') else -1
            if stylist_tab_index == -1:
                # Find the Stylist tab by name
                for i in range(self.tab_widget.count()):
                    if self.tab_widget.tabText(i) == "Stylist":
                        stylist_tab_index = i
                        self._stylist_tab = self.tab_widget.widget(i)
                        break

            if stylist_tab_index != -1:
                is_visible = supports_stylist(provider)
                self.tab_widget.setTabVisible(stylist_tab_index, is_visible)
                logger.debug(f"Stylist tab visibility set to {is_visible} for provider {provider}")

        elif control_type == "vision_model":
            # For vision models, we only need API key presence and OCR build flag
            # The initialize_ocr setting doesn't affect LLM OCR availability
            
            # Define vision model controls for each provider
            vision_controls = [
                ("openai", self.openai_vision_model_label_container, self.openai_vision_model_combo),
                ("google", self.google_vision_model_label_container, self.google_vision_model_edit),
            ]

            api_key_present = bool(self.api_key_edits[provider].text().strip())

            for provider_name, label_container, edit_field in vision_controls:
                show_field = (provider == provider_name)

                # Update visibility for label container
                label_container.setVisible(show_field)

                # Update visibility and enablement for edit field
                edit_field.setVisible(show_field)
                edit_field.setEnabled(show_field and api_key_present)

        elif control_type == "deepl_plan":
            is_deepl = provider == "deepl"

            if hasattr(self, "deepl_plan_label_container"):
                self.deepl_plan_label_container.setVisible(is_deepl)
            if hasattr(self, "deepl_plan_combo"):
                self.deepl_plan_combo.setVisible(is_deepl)
                if is_deepl:
                    # Initialize from settings with fallback
                    current_plan = getattr(self.current_settings, "deepl_plan", None) or config_service.get_setting("deepl_plan") or "free"
                    self.deepl_plan_combo.setCurrentText(current_plan)

        elif control_type == "reasoning_effort":
            is_openai = provider == "openai"
            self.openai_reasoning_effort_label_container.setVisible(is_openai)
            self.openai_reasoning_effort_combo.setVisible(is_openai)
            self.openai_reasoning_effort_combo.setEnabled(is_openai)

    def _update_stylist_tab_visibility(self):
        """Update the visibility of the Stylist tab and related settings based on the current provider."""
        self._update_control_visibility("stylist")

    def _update_vision_model_visibility(self):
        """Update the visibility and enablement of vision model fields based on provider, API key presence, and OCR enabled status."""
        self._update_control_visibility("vision_model")

    def _update_deepl_plan_controls(self):
        """Update the visibility and value of DeepL plan controls based on the current provider."""
        self._update_control_visibility("deepl_plan")

    def _update_reasoning_effort_visibility(self):
        """Show OpenAI reasoning controls only for the OpenAI provider."""
        self._update_control_visibility("reasoning_effort")

    def _load_settings(self, settings=None):
        """Load current settings into the UI.

        ``_form_baseline`` (the deep copy stored at the end of this method)
        is the only source of truth for the next diff-based save; it is
        refreshed nowhere else.
        """
        if settings is None:
            # Read the authoritative in-memory state; no forced disk reload
            settings = config_service.get_settings()
        self.current_settings = settings
        # logger.debug(f"Loading settings - theme: '{settings.theme}'")

        for key, (widget, _, setter) in self.settings_map.items():
            value = getattr(settings, key, None)
            if value is not None:
                if callable(setter):
                    setter(widget, value)
                else:
                    getattr(widget, setter)(value)

        # Load API keys into their respective fields
        for provider in self.api_key_edits.keys():
            api_key = getattr(settings, f"{provider}_api_key", "") or ""
            self.api_key_edits[provider].setText(api_key)

        # Set initial visibility based on current provider
        current_provider = self.api_provider_combo.currentText().lower()
        for provider, edit in self.api_key_edits.items():
            edit.setVisible(provider == current_provider)
        self.api_key_label.setText(f"{current_provider.capitalize()} API Key:")

        provider_name = self.api_provider_combo.currentText()
        model_to_select = getattr(settings, f"{provider_name.lower()}_model", None)
        self._load_models(provider_name=provider_name, model_to_select=model_to_select)

        # Load Text Stylist presets
        try:
            self._load_text_styles(settings)
        except Exception as e:
            logger.warning(f"Failed to load text styles into UI: {e}")

        # Update DeepL plan controls visibility and value
        self._update_deepl_plan_controls()
        self._update_reasoning_effort_visibility()

        # Snapshot the loaded state as the immutable baseline for the next patch save
        self._form_baseline = settings.model_copy(deep=True)

    @staticmethod
    def _normalize_stored_str(value: Any) -> Any:
        """Strip stored strings so UI-side stripping never creates a false diff."""
        return value.strip() if isinstance(value, str) else value

    @classmethod
    def _normalize_baseline_text_styles(cls, styles) -> list:
        """Mirror the table roundtrip normalization for stored text styles.

        Incomplete entries (empty name or prompt) are dropped exactly like
        ``_collect_text_styles_from_ui`` drops them, so stored junk never
        produces a false diff.
        """
        normalized = []
        for style in styles or []:
            if isinstance(style, dict):
                name = (style.get("name") or "").strip()
                prompt = (style.get("prompt") or "").strip()
            else:
                name = str(style).strip()
                prompt = ""
            if name and prompt:
                normalized.append({"name": name, "prompt": prompt})
        return normalized

    def _build_settings_patch(self) -> Dict[str, Any]:
        """Collect form values that differ from the load-time baseline snapshot.

        Raises:
            RuntimeError: when the baseline was never initialized; saving
                against live settings could silently revert external changes.
        """
        baseline = self._form_baseline
        if baseline is None:
            raise RuntimeError(
                "Form baseline is not initialized; refusing to build a settings patch."
            )

        patch: Dict[str, Any] = {}

        # Simple mapped fields: include only values that differ from the baseline
        for key, (widget, getter, _) in self.settings_map.items():
            value = getter(widget) if callable(getter) else getattr(widget, getter)()
            if isinstance(value, str):
                value = value.strip()
            if value != self._normalize_stored_str(getattr(baseline, key, None)):
                patch[key] = value

        # API keys: normalized ("" -> None), included only when changed
        for provider, edit in self.api_key_edits.items():
            key_name = f"{provider}_api_key"
            api_key = edit.text().strip() or None
            if api_key != self._normalize_stored_str(getattr(baseline, key_name, None)):
                patch[key_name] = api_key
                logger.debug(f"API key changed for {provider}: {'****' if api_key else 'None'}")

        # Model selection: only for providers that require a model, never a placeholder.
        # A load-time fallback default counts as baseline until the user changes it.
        provider = self._get_current_provider()
        model_text = self.model_combo.currentText().strip()
        if requires_model_selection(provider) and model_text not in self.MODEL_PLACEHOLDERS:
            model_key = f"{provider}_model"
            effective_baseline = self._loaded_model_defaults.get(
                model_key, getattr(baseline, model_key, None)
            )
            if model_text != self._normalize_stored_str(effective_baseline):
                patch[model_key] = model_text

        # Text Stylist presets: included only when actually changed
        try:
            styles = self._collect_text_styles_from_ui()
            baseline_styles = list(getattr(baseline, "text_styles", []) or [])
            if styles != self._normalize_baseline_text_styles(baseline_styles):
                patch["text_styles"] = styles
        except Exception as e:
            logger.warning(f"Failed to collect text styles from UI: {e}")

        return patch

    def _on_save(self):
        """Apply only the changed values via ConfigService and close on success."""
        try:
            patch = self._build_settings_patch()

            if not patch:
                logger.debug("No settings changed; closing dialog without saving.")
                self.accept()
                return

            logger.debug(f"Saving settings patch with keys: {sorted(patch.keys())}")

            if config_service.update_settings(patch):
                self.accept()
            else:
                QMessageBox.critical(
                    self,
                    "Save Error",
                    "Failed to save settings. Please check the logs and try again.",
                )

        except Exception as e:
            QMessageBox.critical(
                self,
                "Save Error",
                f"An error occurred while saving settings:\n\n{str(e)}",
            )

    def _on_delete_api_key(self):
        """Handle delete API key button click."""
        provider = self._get_current_provider()

        reply = QMessageBox.question(
            self,
            "Confirm Deletion",
            f"Are you sure you want to permanently delete the API key for {provider.capitalize()}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )

        if reply == QMessageBox.StandardButton.Yes:
            try:
                # Use ConfigService as the single source of truth.
                # This will route secure deletion through SettingsManager.save_single_setting(...)
                # and emit "changed" notifications to observers.
                key_name = f"{provider}_api_key"
                if config_service.set_setting(key_name, None):
                    # Clear the field for the current provider
                    self.api_key_edits[provider].setText("")

                    # Reload models to update the UI, which will now show the unconfigured state
                    try:
                        self._load_models(provider_name=self._get_current_provider())
                    except Exception as e:
                        logger.error(f"Failed to reload models after key deletion: {e}")

                    QMessageBox.information(
                        self,
                        "Success",
                        f"API key for {provider.capitalize()} has been deleted.",
                    )
                else:
                    QMessageBox.warning(
                        self,
                        "Deletion Failed",
                        f"Failed to delete the API key for {provider.capitalize()}.",
                    )
            except Exception as e:
                logger.error(f"Error deleting API key for {provider}: {e}")
                QMessageBox.critical(
                    self,
                    "Error",
                    f"An unexpected error occurred while deleting the key: {e}",
                )

    def _on_test_api(self):
        """Handle test API button click."""
        # Get values from UI
        provider = self._get_current_provider()
        api_key = self.api_key_edits[provider].text().strip()

        # Validate input
        if not api_key:
            QMessageBox.warning(self, "Validation Error", "Please enter an API key.")
            return

        # Delegate provider-specific validation to core to avoid duplication
        try:
            if not validate_api_key_format(api_key, provider):
                msg = "Invalid API key format."
                if provider == "openai":
                    msg = "Invalid API key format (expected OpenAI key with 'sk-' prefix and valid structure)."
                elif provider == "google":
                    msg = "Invalid API key format (expected Google key with 'AIza' prefix and valid structure)."
                elif provider == "deepl":
                    msg = "Invalid API key format (expected DeepL key like UUID; free keys may end with ':fx')."
                QMessageBox.warning(self, "Validation Error", msg)
                return
        except Exception as e:
            logger.warning(f"API key validation failed: {e}")
            QMessageBox.warning(self, "Validation Error", "Invalid API key format.")
            return

        # Disable button and show testing state
        self.test_api_button.setEnabled(False)
        self.test_api_button.setText("Testing...")

        # Create and start worker
        self.test_worker = ApiTestWorker(provider, api_key)
        self.app.create_and_run_worker(self.test_worker, self._on_test_finished)

    def _reset_test_button(self):
        """Reset the test API button to its default state."""
        self.test_api_button.setEnabled(True)
        self.test_api_button.setText("Test API")

    def _on_test_finished(self, success: bool, error_msg: str, models: list, source: str):
        """Handle API test completion (models already fetched in worker to avoid second network call)."""
        # Re-enable button
        self._reset_test_button()

        if success:
            QMessageBox.information(self, "Test Successful", "API key is working correctly!")
            # A fresh test outcome supersedes any model load started before it.
            self._models_load_generation += 1
            try:
                current_model = self.model_combo.currentText().strip()
                self._apply_available_models_to_ui(
                    models,
                    current_model,
                    source,
                    self._get_current_provider(),
                )
                logger.info(f"Successfully applied {len(models)} models from {source} after API test without extra fetch.")
            except Exception as e:
                logger.error(f"Failed applying models after API test: {e}")
                QMessageBox.warning(self, "Model Apply Failed", f"API key is valid, but could not apply models: {e}")
        else:
            QMessageBox.warning(self, "Test Failed", f"API test failed: {error_msg}")

    def _load_models(self, provider_name: Optional[str] = None, model_to_select: Optional[str] = None):
        """Start an async model list fetch for the current provider."""
        # Normalize provider name if passed, or get from UI
        provider = (provider_name.strip().lower() if provider_name else self._get_current_provider())

        # Invalidate any in-flight result before handling the new provider state.
        self._models_load_generation += 1
        generation = self._models_load_generation

        logger.debug("=== _load_models called ===")
        logger.debug(f"Loading models for provider: {provider}")
        logger.debug(f"Model to select: '{model_to_select}'")

        # Set model UI visibility based on provider requirements
        requires_model = requires_model_selection(provider)
        self._set_model_ui_visibility(requires_model)
        if not requires_model:
            self.model_combo.clear()
            self.model_combo.addItem("Translation Engine")
            logger.debug("Provider without model selection - model selection hidden/disabled")
            return

        try:
            api_manager = get_api_manager()
            if not api_manager.is_initialized():
                logger.debug("API manager not initialized; skipping model fetch in UI. It will be initialized at app startup.")
                self._apply_available_models_to_ui([], model_to_select, "unconfigured", provider)
                return
        except Exception as e:
            logger.error(f"Failed to prepare model loading: {e}")
            self._apply_available_models_to_ui([], model_to_select, "error", provider)
            return

        # Derive temp_api_key from typed value if it differs from saved and has valid format
        temp_key = None
        try:
            typed_key = self.api_key_edits[provider].text().strip()
            saved_key = getattr(config_service.get_settings(), f"{provider}_api_key", None) or ""
            if typed_key and typed_key != saved_key and validate_api_key_format(typed_key, provider):
                temp_key = typed_key
                logger.debug("Using temporary API key from input for model fetch")
        except Exception as ve:
            logger.debug(f"Temp API key validation skipped or failed: {ve}")

        # Show a placeholder while fetching without blocking the dialog.
        self.model_combo.clear()
        if model_to_select and model_to_select not in self.MODEL_PLACEHOLDERS:
            self.model_combo.addItem(model_to_select)
            self.model_combo.setCurrentText(model_to_select)
        self.model_combo.addItem("Loading models...")

        worker = ModelListWorker(
            provider,
            temp_api_key=temp_key,
            generation=generation,
            model_to_select=model_to_select,
        )
        self.app.create_and_run_worker(worker, self._on_models_loaded)

    def _on_models_loaded(
        self,
        provider: str,
        models: list,
        source: str,
        generation: int,
        model_to_select: Optional[str],
    ):
        """Apply fetched models unless a newer load request superseded them."""
        if generation != self._models_load_generation:
            logger.debug(f"Discarding stale model list for {provider} (generation {generation})")
            return
        self._apply_available_models_to_ui(models, model_to_select, source, provider)

    def _apply_available_models_to_ui(
        self,
        models: list,
        model_to_select: Optional[str],
        source: str,
        provider: str,
    ) -> None:
        """Apply available models to the relevant model selectors."""
        selected_model = self._apply_models_to_ui(models, model_to_select, source)

        # Track load-time fallbacks so dialog-generated defaults are not saved as user changes
        model_key = f"{provider}_model"
        if (
            selected_model
            and selected_model not in self.MODEL_PLACEHOLDERS
            and selected_model != (self._normalize_stored_str(model_to_select) or "")
        ):
            self._loaded_model_defaults[model_key] = selected_model
        else:
            self._loaded_model_defaults.pop(model_key, None)

        if provider == "openai":
            self._apply_openai_vision_models_to_ui(
                models,
                self._get_openai_vision_model_to_select(),
                source,
            )

    def _apply_models_to_ui(self, models: list, current_model: Optional[str], source: str = "unknown") -> str:
        """Apply models to the UI combo box and return the final selected text."""
        logger.debug(f"Applying {len(models)} models to UI from source '{source}': {models}")

        self.model_combo.clear()
        if models:
            self.model_combo.addItems(models)
            logger.info(f"Successfully loaded {len(models)} models from {source.upper()} for the model selection dropdown.")

            # Restore previously selected model if it exists in the new list
            best_match = None
            if current_model:
                # Exact match first
                if current_model in models:
                    best_match = current_model
                else:
                    # Partial match (e.g., "gpt-4" should match "gpt-4-turbo")
                    for model in models:
                        if model.startswith(current_model):
                            best_match = model
                            break
            if best_match:
                self.model_combo.setCurrentText(best_match)
                logger.debug(f"✅ Restored current model: {best_match}")
            else:
                # Select first model as default if no match found
                self.model_combo.setCurrentText(models[0])
                logger.debug(f"✅ Selected default model: {models[0]}")
        else:
            # If no models are available, show a placeholder based on the source
            if source == "unconfigured":
                self.model_combo.addItem("No API key configured")
                logger.debug("❌ No API key configured, cannot select models.")
            elif source == "error":
                self.model_combo.addItem("Failed to retrieve models list")
                logger.debug(f"❌ Failed to get models list (source: {source})")
            else:
                self.model_combo.addItem("No models available")
                logger.debug(f"❌ No models available to select (source: {source})")

        final_text = self.model_combo.currentText().strip()
        logger.debug(f"Final combo box current text: '{final_text}'")
        return final_text

    def _get_openai_vision_model_to_select(self) -> Optional[str]:
        """Return the current OpenAI vision model for combo restoration."""
        current_model = self.openai_vision_model_combo.currentText().strip()
        if current_model:
            return current_model

        return (
            getattr(self.current_settings, "openai_vision_model", None)
            or config_service.get_setting("openai_vision_model")
        )

    def _apply_openai_vision_models_to_ui(
        self,
        models: list,
        current_model: Optional[str],
        source: str,
    ) -> None:
        """Populate the OpenAI vision selector from the standard model list."""
        vision_models = models
        self.openai_vision_model_combo.clear()

        if vision_models:
            self.openai_vision_model_combo.addItems(vision_models)
            if current_model:
                # The editable combo preserves a configured model not returned by the API.
                self.openai_vision_model_combo.setCurrentText(current_model)
            else:
                self.openai_vision_model_combo.setCurrentIndex(0)
        elif current_model:
            # Keep the saved model visible when the API is unavailable or has no matching models.
            self.openai_vision_model_combo.setEditText(current_model)

        logger.debug(
            f"Applied {len(vision_models)} OpenAI vision models from {source}: {vision_models}"
        )

    def _on_provider_changed(self):
        """Handle provider change - update API key field visibility and reload models."""
        if not self.isVisible():
            return

        provider = self._get_current_provider()
        settings = config_service.get_settings()

        # Update API key field visibility - show only the field for the current provider
        for p, edit in self.api_key_edits.items():
            edit.setVisible(p == provider)

        # Update label
        self.api_key_label.setText(f"{provider.capitalize()} API Key:")

        # Get the model that was saved for the new provider (only when needed)
        model_to_restore = getattr(settings, f"{provider}_model", None) if requires_model_selection(provider) else None

        logger.debug(f"🔄 Provider changed to {provider}, attempting to restore model: '{model_to_restore}'")

        self._load_models(provider_name=provider, model_to_select=model_to_restore)
        self._update_stylist_tab_visibility()
        self._update_reasoning_effort_visibility()

        # Update DeepL plan controls visibility and value
        self._update_deepl_plan_controls()

    # SettingsObserver methods
    def on_settings_changed(self, key: str, old_value, new_value):
        """Called when a setting value changes."""
        if key == "theme":
            logger.debug(f"Theme setting changed from {old_value} to {new_value}")
            # Update current settings
            self.current_settings = config_service.get_settings()
            # Update the theme combo box to reflect the change
            if hasattr(self, "theme_combo"):
                self.theme_combo.setCurrentText(new_value)
        elif key == "auto_swap_en_ru":
            logger.debug(f"Auto-swap setting changed from {old_value} to {new_value}")
            self.ocr_auto_swap_checkbox.setChecked(bool(new_value))

    def on_settings_loaded(self, settings):
        """Called when settings are loaded."""
        logger.debug("Settings loaded")
        self.current_settings = settings
        self._load_settings(settings=settings)

    def on_settings_saved(self, settings):
        """Called when settings are saved."""
        logger.debug("Settings saved")
        # API manager reinitialization is now handled by ConfigService
        # Now, update the dialog's state with the new settings
        self.current_settings = settings

    def _load_models_from_key_input(self):
        """Slot for the debounce timer to reload models based on API key input."""
        # A key edit can invalidate an already running request before the next
        # debounced load starts.
        self._models_load_generation += 1
        provider = self._get_current_provider()
        api_key = self.api_key_edits[provider].text().strip()

        # Check if there's any key entered
        if not api_key:
            logger.debug("API key is empty, showing unconfigured state.")
            self._apply_available_models_to_ui([], None, "unconfigured", provider)
            return

        # Validate key format first
        if not validate_api_key_format(api_key, provider):
            logger.debug(f"API key format is invalid for {provider}. Showing format error.")
            # Show format error directly in the model combo
            self.model_combo.clear()
            self.model_combo.addItem("Invalid API key format")
            self.model_combo.setCurrentText("Invalid API key format")
            return

        # Key format is valid, proceed with loading models
        logger.debug(f"API key changed and format is valid for {provider}. Reloading models.")
        # Pass the currently selected model to preserve it if it's still valid
        current_model = self.model_combo.currentText().strip()
        if current_model in self.MODEL_PLACEHOLDERS:
            current_model = None # Don't try to re-select a placeholder
        self._load_models(provider_name=provider, model_to_select=current_model)

