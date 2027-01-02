"""
Settings dialog: one tab per configuration area. Saving writes only the values the user changed.
"""
import sys
from html import escape
from typing import get_args

from PySide6.QtCore import QPoint, QSignalBlocker, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from ..core.config import (
    API_TIMEOUT_MAX,
    API_TIMEOUT_MIN,
    OPENAI_REASONING_EFFORT_OPTIONS,
    GoogleReasoningEffort,
    Settings,
    is_llm_provider,
    is_valid_base_url,
)
from ..core.provider_catalog import APIProvider
from ..core.updater import RELEASES_PAGE
from ..core.version import __version__
from ..services.config_service import SettingsObserver, config_service
from ..utils.help_texts import HELP_TEXTS
from .widgets.hotkey_edit import HotkeyEdit
from .workers import ApiTestWorker, ModelListWorker, UpdateCheckWorker, UpdateDownloadWorker


def _combo_data(combo: QComboBox):
    """(getter, setter) for a combo whose items carry the setting value as data."""
    return combo.currentData, lambda value: combo.setCurrentIndex(combo.findData(value))


def _effort_combo(efforts) -> QComboBox:
    combo = QComboBox()
    for effort in efforts:
        combo.addItem("No override (model default)" if effort == "not_set" else effort, effort)
    return combo


def _hint_label(label: QLabel, help_key: str) -> QWidget:
    """Wrap a label with a "?" button that shows the detailed help text on click."""
    help_text = HELP_TEXTS[help_key]

    container = QWidget()
    layout = QHBoxLayout(container)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(2)
    layout.addWidget(label)

    hint_button = QToolButton(objectName="hintButton")
    hint_button.setText("?")
    hint_button.setAutoRaise(True)
    hint_button.setToolTip(help_text["tooltip"])
    hint_button.clicked.connect(
        lambda: QToolTip.showText(
            hint_button.mapToGlobal(QPoint(0, hint_button.height())), help_text["detailed"], hint_button
        )
    )
    layout.addWidget(hint_button)

    return container


class SettingsDialog(QDialog, SettingsObserver):
    """Settings dialog with tabbed interface for configuration.

    The text in a model combo is the chosen model: a model list that arrives changes the choices, never the text.
    Saving writes what differs from ``_baseline``, the form as it was right after loading.
    """

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setWindowTitle("WhisperBridge Settings")
        self.resize(500, 600)

        # Number of the latest model list request, answers to earlier ones are ignored
        self._model_list_request = 0

        # Loads the model list once the user pauses typing an API key or a Base URL
        self.api_key_debounce_timer = QTimer(self)
        self.api_key_debounce_timer.setSingleShot(True)
        self.api_key_debounce_timer.setInterval(500)
        self.api_key_debounce_timer.timeout.connect(self._load_models)

        layout = QVBoxLayout(self)
        self.tab_widget = QTabWidget()
        layout.addWidget(self.tab_widget)

        self._create_general_tab()
        self._create_api_tab()
        self._create_translation_tab()
        self._create_ocr_tab()
        self._create_hotkeys_tab()
        self._create_stylist_tab()

        self._create_buttons(layout)
        self._init_fields()
        config_service.add_observer(self)
        self.load_settings()

    def select_tab_by_title(self, title: str):
        """Select the tab with this title unless it is hidden."""
        for i in range(self.tab_widget.count()):
            if self.tab_widget.tabText(i) == title and self.tab_widget.isTabVisible(i):
                self.tab_widget.setCurrentIndex(i)

    def _init_fields(self):
        """Map each setting of the form to its (getter, setter). Loading applies them in this order."""
        self._fields = {
            "api_provider": _combo_data(self.api_provider_combo),
            "api_timeout": (self.api_timeout_spin.value, self.api_timeout_spin.setValue),
            "custom_base_url": (self.custom_base_url_edit.text, self.custom_base_url_edit.setText),
            "openai_reasoning_effort": _combo_data(self.openai_reasoning_effort_combo),
            "google_reasoning_effort": _combo_data(self.google_reasoning_effort_combo),
            "deepl_plan": (self.deepl_plan_combo.currentText, self.deepl_plan_combo.setCurrentText),
            "auto_swap_en_ru": (self.ocr_auto_swap_checkbox.isChecked, self.ocr_auto_swap_checkbox.setChecked),
            "system_prompt": (self.system_prompt_edit.toPlainText, self.system_prompt_edit.setPlainText),
            "translate_hotkey": (self.translate_hotkey_edit.text, self.translate_hotkey_edit.setText),
            "quick_translate_hotkey": (self.quick_translate_hotkey_edit.text, self.quick_translate_hotkey_edit.setText),
            "copy_translate_hotkey": (self.copy_translate_hotkey_edit.text, self.copy_translate_hotkey_edit.setText),
            "auto_copy_translated": (
                self.auto_copy_translated_check.isChecked,
                self.auto_copy_translated_check.setChecked,
            ),
            "clipboard_poll_timeout_ms": (
                self.clipboard_poll_timeout_spin.value,
                self.clipboard_poll_timeout_spin.setValue,
            ),
            "log_level": (self.log_level_combo.currentText, self.log_level_combo.setCurrentText),
            "show_notifications": (self.show_notifications_check.isChecked, self.show_notifications_check.setChecked),
            "ocr_llm_prompt": (self.ocr_llm_prompt_edit.toPlainText, self.ocr_llm_prompt_edit.setPlainText),
        }
        for provider, edit in self.api_key_edits.items():
            self._fields[f"{provider}_api_key"] = (
                lambda edit=edit: edit.text().strip() or None,
                lambda value, edit=edit: edit.setText(value or ""),
            )
        for suffix, combos in (("model", self.model_combos), ("vision_model", self.vision_model_combos)):
            for provider, combo in combos.items():
                self._fields[f"{provider}_{suffix}"] = (combo.currentText, combo.setCurrentText)
        self._fields["text_styles"] = (self._collect_text_styles_from_ui, self._populate_styles_table)

    def _create_api_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        provider_group = QGroupBox("API Provider")
        provider_layout = self._provider_form = QFormLayout(provider_group)

        self.api_provider_combo = QComboBox()
        for provider in APIProvider:
            self.api_provider_combo.addItem(provider.label, provider.value)
        self.api_provider_combo.currentIndexChanged.connect(self._on_provider_changed)
        provider_layout.addRow(_hint_label(QLabel("Provider:"), "api.provider"), self.api_provider_combo)

        self.custom_base_url_edit = QLineEdit(placeholderText="e.g., https://openrouter.ai/api/v1")
        self.custom_base_url_edit.textEdited.connect(self.api_key_debounce_timer.start)
        provider_layout.addRow(_hint_label(QLabel("Base URL:"), "api.base_url"), self.custom_base_url_edit)

        # One key field per provider, only the current one is shown
        self.api_key_label = QLabel()
        self.api_key_edits = {
            provider.value: QLineEdit(echoMode=QLineEdit.EchoMode.Password) for provider in APIProvider
        }

        self.delete_api_key_button = QPushButton("Delete")
        self.delete_api_key_button.clicked.connect(self._on_delete_api_key)

        self.test_api_button = QPushButton("Test API")
        self.test_api_button.clicked.connect(self._on_test_api)

        key_layout = QHBoxLayout()
        key_layout.setContentsMargins(0, 0, 0, 0)
        for edit in self.api_key_edits.values():
            edit.textEdited.connect(self.api_key_debounce_timer.start)
            key_layout.addWidget(edit)
        key_layout.addWidget(self.delete_api_key_button)
        key_widget = QWidget()
        key_widget.setLayout(key_layout)

        provider_layout.addRow(_hint_label(self.api_key_label, "api.key"), key_widget)
        provider_layout.addRow(self.test_api_button)

        layout.addWidget(provider_group)

        model_group = QGroupBox("Model Settings")
        model_layout = self._model_form = QFormLayout(model_group)

        # One model field and one vision model field per LLM provider, only the current ones are shown
        llm_providers = [provider.value for provider in APIProvider if is_llm_provider(provider.value)]
        self.model_combos = {provider: QComboBox(editable=True) for provider in llm_providers}
        self.vision_model_combos = {provider: QComboBox(editable=True) for provider in llm_providers}
        for combo in self.model_combos.values():
            model_layout.addRow(_hint_label(QLabel("Model:"), "api.model"), combo)

        # Why the model list is empty
        self.model_status_label = QLabel(objectName="statusLabel")
        model_layout.addRow("", self.model_status_label)

        self.openai_reasoning_effort_combo = _effort_combo(OPENAI_REASONING_EFFORT_OPTIONS)
        model_layout.addRow(
            _hint_label(QLabel("Reasoning Effort:"), "api.reasoning_effort_openai"), self.openai_reasoning_effort_combo
        )

        self.google_reasoning_effort_combo = _effort_combo(get_args(GoogleReasoningEffort))
        model_layout.addRow(
            _hint_label(QLabel("Reasoning Effort:"), "api.reasoning_effort_google"), self.google_reasoning_effort_combo
        )

        self.api_timeout_spin = QSpinBox(minimum=API_TIMEOUT_MIN, maximum=API_TIMEOUT_MAX)
        model_layout.addRow(_hint_label(QLabel("Timeout (seconds):"), "api.timeout"), self.api_timeout_spin)

        for provider, combo in self.vision_model_combos.items():
            label = QLabel(f"{APIProvider(provider).label} Vision Model:")
            model_layout.addRow(_hint_label(label, f"api.vision_model_{provider}"), combo)
        self.vision_model_combos["google"].lineEdit().setPlaceholderText("e.g., gemini-3.6-flash")
        self.model_combos["custom"].lineEdit().setPlaceholderText("Model name from your provider")
        self.vision_model_combos["custom"].lineEdit().setPlaceholderText("Optional vision model")

        # DeepL plan selects the free or pro endpoint
        self.deepl_plan_combo = QComboBox()
        self.deepl_plan_combo.addItems(["free", "pro"])
        self.deepl_plan_combo.setToolTip(HELP_TEXTS["api.deepl_plan"]["tooltip"])
        model_layout.addRow(_hint_label(QLabel("DeepL Plan:"), "api.deepl_plan"), self.deepl_plan_combo)

        layout.addWidget(model_group)
        layout.addStretch()

        self.tab_widget.addTab(tab, "API")

    def _create_translation_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        self.ocr_auto_swap_checkbox = QCheckBox("Auto-swap EN ↔ RU")
        self.ocr_auto_swap_checkbox.setToolTip(HELP_TEXTS["translation.auto_swap"]["tooltip"])
        layout.addWidget(self.ocr_auto_swap_checkbox)

        prompt_group = QGroupBox("System Prompt")
        prompt_layout = QVBoxLayout(prompt_group)
        self.system_prompt_edit = QTextEdit(
            acceptRichText=False, placeholderText="Enter the system prompt for the translation model."
        )
        prompt_layout.addWidget(_hint_label(QLabel("System Prompt:"), "translation.system_prompt"))
        prompt_layout.addWidget(self.system_prompt_edit)
        layout.addWidget(prompt_group)
        layout.addStretch()

        self.tab_widget.addTab(tab, "Translation")

    def _create_ocr_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        ocr_group = QGroupBox("OCR Configuration")
        ocr_layout = QFormLayout(ocr_group)

        self.ocr_llm_prompt_edit = QTextEdit(acceptRichText=False, placeholderText="Enter the prompt for LLM-based OCR.")
        ocr_layout.addRow(_hint_label(QLabel("LLM OCR Prompt:"), "ocr.llm_prompt"), self.ocr_llm_prompt_edit)

        layout.addWidget(ocr_group)
        layout.addStretch()

        self.tab_widget.addTab(tab, "OCR")

    def _create_hotkeys_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        hotkey_group = QGroupBox("Hotkey Configuration")
        hotkey_layout = QFormLayout(hotkey_group)

        self.quick_translate_hotkey_edit = HotkeyEdit()
        hotkey_layout.addRow(
            _hint_label(QLabel("Show Translator Window:"), "hotkeys.show_translator"), self.quick_translate_hotkey_edit
        )

        self.translate_hotkey_edit = HotkeyEdit()
        hotkey_layout.addRow(
            _hint_label(QLabel("Capture screen region (OCR):"), "hotkeys.capture_screen"), self.translate_hotkey_edit
        )

        self.copy_translate_hotkey_edit = HotkeyEdit()
        hotkey_layout.addRow(
            _hint_label(QLabel("Copy→Translate Hotkey:"), "hotkeys.copy_translate"), self.copy_translate_hotkey_edit
        )

        layout.addWidget(hotkey_group)

        layout.addWidget(QLabel("Use format like 'ctrl+shift+t' or 'alt+f1'", objectName="hotkeysHelpLabel"))

        copy_group = QGroupBox("Copy-Translate Options")
        copy_layout = QFormLayout(copy_group)

        self.auto_copy_translated_check = QCheckBox("Automatically copy translated text to clipboard (hotkey mode)")
        self.auto_copy_translated_check.setToolTip(HELP_TEXTS["hotkeys.auto_copy_hotkey"]["tooltip"])
        copy_layout.addRow(self.auto_copy_translated_check)

        self.clipboard_poll_timeout_spin = QSpinBox(minimum=500, maximum=10000, singleStep=100)
        copy_layout.addRow("Clipboard polling timeout (ms):", self.clipboard_poll_timeout_spin)
        layout.addWidget(copy_group)

        layout.addStretch()

        self.tab_widget.addTab(tab, "Hotkeys")

    def _create_general_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        ui_group = QGroupBox("User Interface")
        ui_layout = QFormLayout(ui_group)

        self.log_level_combo = QComboBox()
        self.log_level_combo.addItems(["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"])
        ui_layout.addRow(_hint_label(QLabel("Log level:"), "general.log_level"), self.log_level_combo)

        self.show_notifications_check = QCheckBox("Show notifications")
        ui_layout.addRow(self.show_notifications_check)

        self.update_button = QPushButton("Check for updates")
        self.update_button.clicked.connect(self._on_check_updates)
        if not getattr(sys, "frozen", False):
            self.update_button.hide()  # Only the packaged exe can update itself
        version_row = QHBoxLayout()
        version_row.addWidget(QLabel(__version__))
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
        tab = QWidget()
        layout = QVBoxLayout(tab)

        group = QGroupBox("Text Stylist Presets")
        gl = QVBoxLayout(group)

        self.styles_table = QTableWidget(columnCount=2)
        self.styles_table.setHorizontalHeaderLabels(["Name", "Prompt"])
        header = self.styles_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.styles_table.setWordWrap(True)
        self.styles_table.setSelectionBehavior(self.styles_table.SelectionBehavior.SelectRows)
        self.styles_table.setSelectionMode(self.styles_table.SelectionMode.ExtendedSelection)
        self.styles_table.setEditTriggers(self.styles_table.EditTrigger.AllEditTriggers)

        gl.addWidget(self.styles_table)

        btn_row = QHBoxLayout()
        self.add_style_btn = QPushButton("Add")
        self.del_style_btn = QPushButton("Delete Selected")
        self.reset_style_btn = QPushButton("Reset to Defaults")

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

    def _append_style_row(self, name: str, prompt: str) -> int:
        row = self.styles_table.rowCount()
        self.styles_table.insertRow(row)
        self.styles_table.setItem(row, 0, QTableWidgetItem(name))
        self.styles_table.setItem(row, 1, QTableWidgetItem(prompt))
        return row

    def _populate_styles_table(self, styles: list):
        self.styles_table.setRowCount(0)
        for style in styles:
            self._append_style_row(style.get("name", "").strip(), style.get("prompt", "").strip())

    def _collect_text_styles_from_ui(self) -> list:
        """Collect the table rows that have both a name and a prompt."""
        styles = []
        for row in range(self.styles_table.rowCount()):
            name = self.styles_table.item(row, 0).text().strip()
            prompt = self.styles_table.item(row, 1).text().strip()
            if name and prompt:
                styles.append({"name": name, "prompt": prompt})
        return styles

    def _on_add_style(self):
        """Add a style row and start editing its name."""
        row = self._append_style_row("New Style", "Describe how to rewrite the text. Only return the rewritten text.")
        self.styles_table.setCurrentCell(row, 0)
        self.styles_table.editItem(self.styles_table.item(row, 0))

    def _on_delete_selected_styles(self):
        # Bottom up, so that removing a row does not shift the ones still to be removed
        for row in sorted({index.row() for index in self.styles_table.selectedIndexes()}, reverse=True):
            self.styles_table.removeRow(row)

    def _on_reset_styles_defaults(self):
        self._populate_styles_table(Settings.model_fields["text_styles"].default)

    def _create_buttons(self, layout):
        button_layout = QHBoxLayout()

        self.save_button = QPushButton("Save", objectName="save_button")
        self.save_button.clicked.connect(self._on_save)
        button_layout.addWidget(self.save_button)

        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        button_layout.addWidget(self.cancel_button)

        layout.addLayout(button_layout)

    def _provider(self) -> str:
        return self.api_provider_combo.currentData()

    def load_settings(self):
        """Fill the form with the saved settings."""
        settings = config_service.get_settings()
        # The provider is applied once below, when every field has its value
        with QSignalBlocker(self.api_provider_combo):
            for key, (_, setter) in self._fields.items():
                setter(getattr(settings, key))
        self._on_provider_changed()
        self._baseline = {**settings.model_dump(), **self._read_form()}

    def _on_provider_changed(self):
        """Show the controls of the chosen provider."""
        provider = self._provider()
        self._provider_form.setRowVisible(self.custom_base_url_edit, provider == APIProvider.CUSTOM.value)
        for name, edit in self.api_key_edits.items():
            edit.setVisible(name == provider)
        self.api_key_label.setText(f"{APIProvider(provider).label} API Key:")

        for combos in (self.model_combos, self.vision_model_combos):
            for name, combo in combos.items():
                self._model_form.setRowVisible(combo, name == provider)
        for field, visible in (
            (self.openai_reasoning_effort_combo, provider == "openai"),
            (self.google_reasoning_effort_combo, provider == "google"),
            (self.deepl_plan_combo, provider == "deepl"),
        ):
            self._model_form.setRowVisible(field, visible)
        self.tab_widget.setTabVisible(self.tab_widget.indexOf(self._stylist_tab), is_llm_provider(provider))

        self._load_models()

    def _base_url_problem(self) -> str:
        """Why the Base URL in the form cannot be used, "" if it can."""
        base_url = self.custom_base_url_edit.text().strip()
        if not base_url:
            return "Enter a Base URL for Custom."
        if not is_valid_base_url(base_url):
            return "The Base URL for Custom is not valid."
        return ""

    def _load_models(self, send_key_to_new_address: bool = False):
        """Request the model list for the provider and API key shown in the form.

        An unsaved Base URL may be half-typed, so it gets the key only after a click on Test API.
        """
        self.api_key_debounce_timer.stop()  # this request replaces the one that was waiting
        self._model_list_request += 1
        provider = self._provider()
        api_key = self.api_key_edits[provider].text().strip()
        base_url = self.custom_base_url_edit.text().strip() if provider == APIProvider.CUSTOM.value else None
        problem = self._base_url_problem() if base_url is not None else ""
        address_changed = base_url is not None and base_url != config_service.get_setting("custom_base_url")
        if not is_llm_provider(provider):
            self._model_form.setRowVisible(self.model_status_label, False)
        elif not api_key:
            self._show_model_list([], "No API key configured")
        elif problem:
            self._show_model_list([], problem)
        elif not APIProvider(provider).accepts_key(api_key):
            self._show_model_list([], "Invalid API key format")
        elif address_changed and not send_key_to_new_address:
            self._show_model_list([], "Press Test API to load the models")
        else:
            self._show_model_list([], "Loading models...")
            changed = api_key != config_service.get_setting(f"{provider}_api_key") or address_changed
            worker = ModelListWorker(
                provider, api_key if changed else None, self._model_list_request, base_url if changed else None
            )
            # A bound method, so that the answer is delivered in the dialog's thread
            self.app.create_and_run_worker(worker, self._on_models_loaded)

    def _on_models_loaded(self, models: list, problem: str, request: int):
        if request == self._model_list_request:
            self._show_model_list(models, problem)

    def _show_model_list(self, models: list, status: str = ""):
        """Replace the models offered by the combos of the current provider, keeping their text."""
        provider = self._provider()
        for combo in (self.model_combos[provider], self.vision_model_combos[provider]):
            text = combo.currentText()
            combo.clear()
            combo.addItems(models)
            combo.setCurrentIndex(combo.findText(text))
            combo.setEditText(text)
        self.model_status_label.setText(status)
        self._model_form.setRowVisible(self.model_status_label, bool(status))

    def _read_form(self) -> dict:
        values = {}
        for key, (getter, _) in self._fields.items():
            value = getter()
            values[key] = value.strip() if isinstance(value, str) else value
        return values

    def _on_save(self):
        """Save only the changed values and close on success."""
        patch = {key: value for key, value in self._read_form().items() if value != self._baseline.get(key)}
        provider = self._provider()
        base_url = self.custom_base_url_edit.text().strip()
        problem = self._base_url_problem()

        if problem and (provider == APIProvider.CUSTOM.value or base_url):
            QMessageBox.warning(self, "Validation Error", problem)
            return
        if provider == APIProvider.CUSTOM.value and not self.model_combos["custom"].currentText().strip():
            QMessageBox.warning(self, "Validation Error", "Choose a model for Custom.")
            return

        for provider_name in self.model_combos:
            if provider_name == APIProvider.CUSTOM.value:
                continue  # checked above; its models may stay empty while another provider is used
            for suffix, name in (("model", "model"), ("vision_model", "vision model")):
                if patch.get(f"{provider_name}_{suffix}") == "":
                    label = APIProvider(provider_name).label
                    QMessageBox.warning(self, "Validation Error", f"Choose a {name} for {label}.")
                    return

        if not patch or config_service.update_settings(patch):
            self.accept()
        else:
            QMessageBox.critical(
                self,
                "Save Error",
                "Failed to save settings. Please check the logs and try again.",
            )

    def _on_delete_api_key(self):
        provider = self._provider()
        label = APIProvider(provider).label

        reply = QMessageBox.question(
            self,
            "Confirm Deletion",
            f"Are you sure you want to permanently delete the API key for {label}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        key_name = f"{provider}_api_key"
        if config_service.set_setting(key_name, None):
            # Otherwise typing the same key again would not count as a change
            self._baseline[key_name] = None
            self.api_key_edits[provider].clear()
            self._load_models()
            QMessageBox.information(self, "Success", f"API key for {label} has been deleted.")
        else:
            QMessageBox.warning(self, "Deletion Failed", f"Failed to delete the API key for {label}.")

    def _on_test_api(self):
        provider = self._provider()
        api_key = self.api_key_edits[provider].text().strip()
        is_custom = provider == APIProvider.CUSTOM.value

        if not api_key:
            QMessageBox.warning(self, "Validation Error", "Please enter an API key.")
            return
        problem = self._base_url_problem() if is_custom else ""
        if problem:
            QMessageBox.warning(self, "Validation Error", problem)
            return

        catalog_entry = APIProvider(provider)
        if not catalog_entry.accepts_key(api_key):
            QMessageBox.warning(
                self,
                "Validation Error",
                f"Invalid API key format. {catalog_entry.label} API keys {catalog_entry.key_look}.",
            )
            return

        # The click is the permission to send the key to the typed address. The list is requested before the
        # model check on purpose: with a new address only this button loads it, and without it there is no model to choose.
        self._load_models(send_key_to_new_address=True)
        model = self.model_combos["custom"].currentText().strip() if is_custom else ""
        if is_custom and not model:
            QMessageBox.warning(self, "Validation Error", "Choose or type a model for Custom, then click Test API again.")
            return
        base_url = self.custom_base_url_edit.text().strip() if is_custom else ""

        self.test_api_button.setEnabled(False)
        self.test_api_button.setText("Testing...")

        worker = ApiTestWorker(provider, api_key, self.deepl_plan_combo.currentText(), base_url, model)
        self.app.create_and_run_worker(worker, self._on_test_finished)

    def _on_test_finished(self, success: bool, error_message: str):
        self.test_api_button.setEnabled(True)
        self.test_api_button.setText("Test API")

        if success:
            QMessageBox.information(self, "Test Successful", "API key is working correctly!")
        else:
            QMessageBox.warning(self, "Test Failed", f"API test failed: {error_message}")

    def on_settings_changed(self, key: str, old_value, new_value):
        """Follow what the translator window can change while this dialog is open."""
        # A hidden dialog is reloaded when it is opened
        if self.isVisible() and key in ("auto_swap_en_ru", "api_provider"):
            _, setter = self._fields[key]
            setter(new_value)
            self._baseline[key] = new_value
