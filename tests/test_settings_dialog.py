"""Behaviour of the settings dialog, through the real UIService, ConfigService and key store.

The stand-ins are the app's worker starter, message boxes, the API manager (network clients) and
logging setup, which would replace the log sinks of the whole test run.
"""

import sys

import keyring
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QLineEdit, QMessageBox, QTableWidgetSelectionRange, QToolButton, QToolTip

from whisperbridge.core.config import Settings
from whisperbridge.core.updater import RELEASES_PAGE, Update
from whisperbridge.services.config_service import ConfigService, config_service
from whisperbridge.ui_qt.workers import ApiTestWorker, ModelListWorker, UpdateCheckWorker, UpdateDownloadWorker
from whisperbridge.utils.help_texts import HELP_TEXTS

KEYS = {
    "openai": "sk-" + "a" * 24,
    "google": "AQ." + "b" * 50,
    "deepl": "12345678-1234-1234-1234-123456789abc:fx",
}
OTHER_OPENAI_KEY = "sk-" + "z" * 24
UPDATE = Update("9.9.9", "https://example.test/WhisperBridge.exe", "sha256:0")


class Workers(list):
    """Stands in for QtApp.create_and_run_worker: a test answers a request by calling its on_finished."""

    def __call__(self, worker, on_finished):
        self.append((worker, on_finished))

    def of(self, worker_class):
        return [(worker, on_finished) for worker, on_finished in self if isinstance(worker, worker_class)]

    def answer_models(self, models, problem="", number=-1):
        worker, on_finished = self.of(ModelListWorker)[number]
        on_finished(models, problem, worker.request)


@pytest.fixture(autouse=True)
def outside_world(mocker):
    mocker.patch("whisperbridge.core.api_manager.get_api_manager")
    mocker.patch("whisperbridge.core.logger.setup_logging")


@pytest.fixture(autouse=True)
def messages(mocker):
    return {name: mocker.patch.object(QMessageBox, name) for name in ("information", "warning", "critical", "question")}


@pytest.fixture
def workers(ui):
    recorder = Workers()
    ui.app.create_and_run_worker = recorder
    return recorder


@pytest.fixture
def open_dialog(ui, workers):
    def open_settings(tab_title=None):
        ui.open_settings(tab_title=tab_title)
        ui.notifier.error.assert_not_called()
        return ui.settings_dialog

    return open_settings


def store(**values):
    assert config_service.update_settings(values)


def store_keys(*providers):
    store(**{f"{provider}_api_key": KEYS[provider] for provider in providers})


def saved() -> Settings:
    """The settings as the next start of the application would read them."""
    return ConfigService().get_settings()


def choose(combo, data):
    combo.setCurrentIndex(combo.findData(data))


def items(combo):
    return [combo.itemText(i) for i in range(combo.count())]


def current_tab(dialog):
    return dialog.tab_widget.tabText(dialog.tab_widget.currentIndex())


def model_fields(dialog):
    """The four model fields, by the setting each one edits."""
    return {
        **{f"{provider}_model": combo for provider, combo in dialog.model_combos.items()},
        **{f"{provider}_vision_model": combo for provider, combo in dialog.vision_model_combos.items()},
    }


def field_items(dialog):
    return {key: items(combo) for key, combo in model_fields(dialog).items()}


def field_texts(dialog):
    return {key: combo.currentText() for key, combo in model_fields(dialog).items()}


def visible_labels(dialog):
    return {label.text() for label in dialog.findChildren(QLabel) if label.isVisible()}


def model_status(dialog):
    """The text of the row under the model combo, None when the row is hidden."""
    dialog.select_tab_by_title("API")
    return dialog.model_status_label.text() if dialog.model_status_label.isVisible() else None


def type_key(dialog, provider, text):
    edit = dialog.api_key_edits[provider]
    edit.clear()
    QTest.keyClicks(edit, text)


def table_rows(dialog):
    table = dialog.styles_table
    return [{"name": table.item(row, 0).text(), "prompt": table.item(row, 1).text()} for row in range(table.rowCount())]


# --- Opening ------------------------------------------------------------------------


def test_first_opening_requests_the_model_list_exactly_once(open_dialog, workers, qtbot):
    store_keys("google")
    store(api_provider="google")  # not the provider a new combo starts with

    open_dialog()
    qtbot.wait(700)  # longer than the pause after typing a key

    assert len(workers.of(ModelListWorker)) == 1


def test_opening_again_keeps_unsaved_edits_and_switches_to_the_requested_tab(open_dialog, workers):
    store_keys("openai")
    dialog = open_dialog()
    dialog.api_timeout_spin.setValue(45)

    assert open_dialog(tab_title="Hotkeys") is dialog

    assert dialog.api_timeout_spin.value() == 45
    assert current_tab(dialog) == "Hotkeys"
    assert len(workers.of(ModelListWorker)) == 1


def test_cancel_and_open_shows_the_saved_values_again(open_dialog):
    dialog = open_dialog()
    dialog.api_timeout_spin.setValue(45)
    dialog.cancel_button.click()
    assert not dialog.isVisible()

    assert open_dialog() is dialog

    assert dialog.isVisible()
    assert dialog.api_timeout_spin.value() == Settings().api_timeout


def test_edit_styles_button_of_the_translator_opens_the_stylist_tab(ui, workers):
    ui.toggle_overlay()

    ui.overlay_windows["main"].view.edit_styles_btn.click()

    assert ui.settings_dialog.isVisible()
    assert current_tab(ui.settings_dialog) == "Stylist"


def test_stylist_tab_follows_the_provider_and_returns_after_cancel(open_dialog):
    dialog = open_dialog(tab_title="API")
    choose(dialog.api_provider_combo, "deepl")

    stylist = next(i for i in range(dialog.tab_widget.count()) if dialog.tab_widget.tabText(i) == "Stylist")
    assert not dialog.tab_widget.isTabVisible(stylist)
    dialog.select_tab_by_title("Stylist")
    assert current_tab(dialog) == "API"

    dialog.cancel_button.click()
    open_dialog(tab_title="Stylist")

    assert dialog.tab_widget.isTabVisible(stylist)
    assert current_tab(dialog) == "Stylist"


@pytest.mark.parametrize(
    "provider, key_label, rows",
    [
        ("openai", "OpenAI API Key:", {"Model:", "Reasoning Effort:", "OpenAI Vision Model:"}),
        ("google", "Google API Key:", {"Model:", "Reasoning Effort:", "Google Vision Model:"}),
        ("deepl", "DeepL API Key:", {"DeepL Plan:"}),
        ("custom", "Custom API Key:", {"Base URL:", "Model:", "Custom Vision Model:"}),
    ],
)
def test_only_the_controls_of_the_provider_are_shown(open_dialog, provider, key_label, rows):
    provider_rows = {
        "Base URL:", "Model:", "Reasoning Effort:", "OpenAI Vision Model:", "Google Vision Model:",
        "DeepL Plan:", "Custom Vision Model:",
    }
    dialog = open_dialog(tab_title="API")
    choose(dialog.api_provider_combo, "google" if provider == "deepl" else "deepl")

    choose(dialog.api_provider_combo, provider)

    assert {name for name, edit in dialog.api_key_edits.items() if edit.isVisible()} == {provider}
    assert {edit.echoMode() for edit in dialog.api_key_edits.values()} == {QLineEdit.EchoMode.Password}
    assert key_label in visible_labels(dialog)
    assert visible_labels(dialog) & provider_rows == rows
    assert dialog.custom_base_url_edit.isVisible() == (provider == "custom")
    assert {key for key, combo in model_fields(dialog).items() if combo.isVisible()} == (
        set() if provider == "deepl" else {f"{provider}_model", f"{provider}_vision_model"}
    )
    assert dialog.openai_reasoning_effort_combo.isVisible() == (provider == "openai")
    assert dialog.google_reasoning_effort_combo.isVisible() == (provider == "google")
    assert dialog.deepl_plan_combo.isVisible() == ("DeepL Plan:" in rows)
    assert (model_status(dialog) is None) == (provider == "deepl")  # no key is stored


def test_hint_button_shows_the_detailed_help(open_dialog, mocker):
    show_text = mocker.patch.object(QToolTip, "showText")
    dialog = open_dialog(tab_title="API")
    caption = next(label for label in dialog.findChildren(QLabel) if label.text() == "Provider:")

    caption.parentWidget().findChild(QToolButton).click()

    assert show_text.call_args.args[1] == HELP_TEXTS["api.provider"]["detailed"]


def test_reasoning_effort_choices_are_labelled(open_dialog):
    dialog = open_dialog()

    assert items(dialog.openai_reasoning_effort_combo) == [
        "No override (model default)", "none", "low", "medium", "high", "xhigh"
    ]
    assert items(dialog.google_reasoning_effort_combo) == [
        "No override (model default)", "minimal", "low", "medium", "high"
    ]


@pytest.mark.parametrize("frozen", [False, True])
def test_update_button_is_offered_only_by_the_packaged_app(open_dialog, monkeypatch, frozen):
    monkeypatch.setattr(sys, "frozen", frozen, raising=False)

    dialog = open_dialog(tab_title="General")

    assert dialog.update_button.isVisible() == frozen


# --- Loading and saving every setting -------------------------------------------------


def combo_data(name):
    return (lambda d: getattr(d, name).currentData()), (lambda d, value: choose(getattr(d, name), value))


def combo_text(name):
    return (lambda d: getattr(d, name).currentText()), (lambda d, value: getattr(d, name).setCurrentText(value))


def model_field(key):
    read = lambda d: model_fields(d)[key].currentText()
    return read, (lambda d, value: model_fields(d)[key].setCurrentText(value))


def spin(name):
    return (lambda d: getattr(d, name).value()), (lambda d, value: getattr(d, name).setValue(value))


def check(name):
    return (lambda d: getattr(d, name).isChecked()), (lambda d, value: getattr(d, name).setChecked(value))


def line(name):
    return (lambda d: getattr(d, name).text()), (lambda d, value: getattr(d, name).setText(value))


def text_area(name):
    return (lambda d: getattr(d, name).toPlainText()), (lambda d, value: getattr(d, name).setPlainText(value))


def api_key(provider):
    return (
        lambda d: d.api_key_edits[provider].text(),
        lambda d, value: d.api_key_edits[provider].setText(value),
    )


def rename_first_style(dialog, styles):
    dialog.styles_table.item(0, 0).setText(styles[0]["name"])


# key, stored value, new value, (read the widget, change the widget), other stored values
FORM = [
    ("api_provider", "google", "deepl", combo_data("api_provider_combo"), {}),
    ("api_timeout", 33, 44, spin("api_timeout_spin"), {}),
    ("openai_reasoning_effort", "high", "low", combo_data("openai_reasoning_effort_combo"), {}),
    ("google_reasoning_effort", "high", "medium", combo_data("google_reasoning_effort_combo"), {"api_provider": "google"}),
    ("deepl_plan", "pro", "free", combo_text("deepl_plan_combo"), {"api_provider": "deepl"}),
    ("auto_swap_en_ru", True, False, check("ocr_auto_swap_checkbox"), {}),
    ("system_prompt", "stored prompt", "new prompt", text_area("system_prompt_edit"), {}),
    ("ocr_llm_prompt", "stored OCR prompt", "new OCR prompt", text_area("ocr_llm_prompt_edit"), {}),
    ("openai_model", "stored-model", "new-model", model_field("openai_model"), {}),
    ("google_model", "stored-gemini", "new-gemini", model_field("google_model"), {"api_provider": "google"}),
    ("openai_vision_model", "stored-vision", "new-vision", model_field("openai_vision_model"), {}),
    (
        "google_vision_model",
        "stored-g-vision",
        "new-g-vision",
        model_field("google_vision_model"),
        {"api_provider": "google"},
    ),
    ("custom_base_url", "https://old.example.test/v1", "https://new.example.test/v1", line("custom_base_url_edit"), {}),
    ("custom_model", "stored-custom", "new-custom", model_field("custom_model"), {}),
    ("custom_vision_model", "stored-c-vis", "new-c-vis", model_field("custom_vision_model"), {}),
    ("translate_hotkey", "ctrl+alt+1", "ctrl+alt+2", line("translate_hotkey_edit"), {}),
    ("quick_translate_hotkey", "ctrl+alt+3", "ctrl+alt+4", line("quick_translate_hotkey_edit"), {}),
    ("copy_translate_hotkey", "ctrl+alt+5", "ctrl+alt+6", line("copy_translate_hotkey_edit"), {}),
    ("auto_copy_translated", True, False, check("auto_copy_translated_check"), {}),
    ("clipboard_poll_timeout_ms", 1500, 2500, spin("clipboard_poll_timeout_spin"), {}),
    ("log_level", "ERROR", "DEBUG", combo_text("log_level_combo"), {}),
    ("show_notifications", True, False, check("show_notifications_check"), {}),
    ("openai_api_key", KEYS["openai"], OTHER_OPENAI_KEY, api_key("openai"), {}),
    ("google_api_key", KEYS["google"], "AIza" + "c" * 35, api_key("google"), {}),
    ("deepl_api_key", KEYS["deepl"], "87654321-4321-4321-4321-cba987654321", api_key("deepl"), {}),
    ("custom_api_key", "stored-key", "new-key", api_key("custom"), {}),
    (
        "text_styles",
        [{"name": "Stored", "prompt": "Do it"}],
        [{"name": "Renamed", "prompt": "Do it"}],
        (table_rows, rename_first_style),
        {},
    ),
]


@pytest.mark.parametrize("key, stored, new, widget, others", FORM, ids=[case[0] for case in FORM])
def test_setting_is_shown_and_a_change_saves_only_it(open_dialog, key, stored, new, widget, others):
    read, change = widget
    store(**{key: stored}, **others)
    dialog = open_dialog()
    assert read(dialog) == stored
    before = saved().model_dump()

    change(dialog, new)
    dialog.save_button.click()

    assert not dialog.isVisible()
    assert saved().model_dump() == {**before, key: new}


def test_untouched_form_saves_nothing(open_dialog, workers):
    store(
        openai_api_key=f" {KEYS['openai']} ",
        openai_model=" my-model ",
        openai_vision_model=" my-vision ",
        system_prompt="  padded prompt  ",
        text_styles=[{"name": " Padded ", "prompt": " text "}, {"name": "", "prompt": "no name"}],
    )
    settings = config_service.get_settings()
    dialog = open_dialog()
    workers.answer_models(["another-model"])

    dialog.save_button.click()

    assert not dialog.isVisible()
    assert config_service.get_settings() is settings  # saving would have replaced the object
    assert dialog.model_combos["openai"].currentText().strip() == "my-model"
    assert dialog.vision_model_combos["openai"].currentText().strip() == "my-vision"


def test_a_setting_changed_elsewhere_survives_saving_another_one(open_dialog):
    dialog = open_dialog()
    store(system_prompt="changed elsewhere")

    dialog.api_timeout_spin.setValue(45)
    dialog.save_button.click()

    assert saved().system_prompt == "changed elsewhere"
    assert saved().api_timeout == 45


TYPED_MODELS = {
    "openai_model": "typed-openai",
    "openai_vision_model": "typed-openai-vision",
    "google_model": "typed-google",
    "google_vision_model": "typed-google-vision",
    "custom_model": "typed-custom",
    "custom_vision_model": "typed-custom-vision",
}


def type_models_of_both_providers(dialog):
    """Type into the fields of each provider while it is the chosen one."""
    for provider in ("openai", "google", "custom"):
        choose(dialog.api_provider_combo, provider)
        dialog.model_combos[provider].setEditText(TYPED_MODELS[f"{provider}_model"])
        dialog.vision_model_combos[provider].setEditText(TYPED_MODELS[f"{provider}_vision_model"])


@pytest.mark.parametrize("other", ["openai", "google", "deepl", "custom"])
def test_typed_models_survive_looking_at_another_provider(open_dialog, other):
    dialog = open_dialog()
    type_models_of_both_providers(dialog)

    choose(dialog.api_provider_combo, other)
    choose(dialog.api_provider_combo, "openai")
    choose(dialog.api_provider_combo, "google")

    assert field_texts(dialog) == TYPED_MODELS


def test_typed_models_survive_a_provider_change_made_elsewhere(open_dialog):
    dialog = open_dialog()
    type_models_of_both_providers(dialog)

    store(api_provider="google")
    store(api_provider="openai")

    assert field_texts(dialog) == TYPED_MODELS


def test_save_writes_the_typed_models_of_both_providers(open_dialog):
    dialog = open_dialog()
    type_models_of_both_providers(dialog)
    choose(dialog.api_provider_combo, "deepl")

    dialog.save_button.click()

    assert {key: getattr(saved(), key) for key in TYPED_MODELS} == TYPED_MODELS


def test_cancel_and_open_forgets_the_typed_models_of_both_providers(open_dialog):
    dialog = open_dialog()
    before = field_texts(dialog)
    type_models_of_both_providers(dialog)
    dialog.cancel_button.click()

    open_dialog()

    assert field_texts(dialog) == before == {key: getattr(saved(), key) for key in before}


def test_typed_text_is_saved_without_surrounding_spaces(open_dialog):
    dialog = open_dialog()
    dialog.system_prompt_edit.setPlainText("  typed prompt \n")
    dialog.model_combos["openai"].setEditText("  typed-model ")

    dialog.save_button.click()

    assert (saved().system_prompt, saved().openai_model) == ("typed prompt", "typed-model")


@pytest.mark.parametrize("emptied", ["", "   "], ids=["empty", "spaces"])
@pytest.mark.parametrize("key, warning", [
    ("openai_model", "Choose a model for OpenAI."),
    ("openai_vision_model", "Choose a vision model for OpenAI."),
    ("google_model", "Choose a model for Google."),
    ("google_vision_model", "Choose a vision model for Google."),
])
def test_emptied_model_field_stops_saving_until_a_model_is_chosen(open_dialog, messages, key, warning, emptied):
    provider = key.split("_")[0]
    store(api_provider=provider)
    dialog = open_dialog()
    before = saved().model_dump()
    dialog.api_timeout_spin.setValue(45)
    model_fields(dialog)[key].setEditText(emptied)
    choose(dialog.api_provider_combo, "deepl")  # the warning has to name a provider that is not shown

    dialog.save_button.click()

    assert dialog.isVisible()
    assert saved().model_dump() == before
    messages["warning"].assert_called_once_with(dialog, "Validation Error", warning)

    model_fields(dialog)[key].setEditText("chosen-model")
    dialog.save_button.click()

    assert not dialog.isVisible()
    assert saved().model_dump() == {**before, key: "chosen-model", "api_provider": "deepl", "api_timeout": 45}


def test_a_model_saved_empty_earlier_does_not_stop_another_change(open_dialog, messages):
    store(openai_model="", openai_vision_model="", google_model="", google_vision_model="")
    dialog = open_dialog()

    dialog.api_timeout_spin.setValue(45)
    dialog.save_button.click()

    assert not dialog.isVisible()
    assert saved().api_timeout == 45
    messages["warning"].assert_not_called()


def test_custom_provider_needs_a_valid_base_url_and_a_model(open_dialog, messages):
    dialog = open_dialog(tab_title="API")
    choose(dialog.api_provider_combo, "custom")
    dialog.api_key_edits["custom"].setText("any-key")
    dialog.custom_base_url_edit.setText("not-a-url")
    dialog.model_combos["custom"].setEditText("my-model")

    dialog.save_button.click()
    assert dialog.isVisible()
    messages["warning"].assert_called_with(dialog, "Validation Error", "The Base URL for Custom is not valid.")
    messages["warning"].reset_mock()

    dialog.custom_base_url_edit.setText("")
    dialog.save_button.click()
    assert messages["warning"].call_args.args[2] == "Enter a Base URL for Custom."
    messages["warning"].reset_mock()

    dialog.custom_base_url_edit.setText("https://api.example.test/v1")
    dialog.model_combos["custom"].setEditText("")
    dialog.save_button.click()
    assert messages["warning"].call_args.args[2] == "Choose a model for Custom."

    dialog.model_combos["custom"].setEditText("my-model")
    dialog.save_button.click()
    assert not dialog.isVisible()
    settings = saved()
    assert (settings.api_provider, settings.custom_base_url, settings.custom_model, settings.custom_api_key) == (
        "custom", "https://api.example.test/v1", "my-model", "any-key"
    )
    assert settings.custom_vision_model == ""


def test_custom_vision_model_can_be_left_empty(open_dialog, messages):
    store(
        api_provider="custom", custom_api_key="any-key", custom_base_url="https://api.example.test/v1",
        custom_model="my-model", custom_vision_model="a-vision-model",
    )
    dialog = open_dialog(tab_title="API")
    dialog.vision_model_combos["custom"].setEditText("")

    dialog.save_button.click()

    assert not dialog.isVisible()
    assert saved().custom_vision_model == ""
    messages["warning"].assert_not_called()


def test_custom_fields_can_be_cleared_while_another_provider_is_saved(open_dialog, messages):
    store(
        api_provider="custom", custom_api_key="any-key", custom_model="my-model",
        custom_base_url="https://api.example.test/v1",
    )
    store_keys("openai")
    dialog = open_dialog(tab_title="API")
    dialog.model_combos["custom"].setEditText("")
    dialog.custom_base_url_edit.clear()
    choose(dialog.api_provider_combo, "openai")

    dialog.save_button.click()

    assert not dialog.isVisible()
    messages["warning"].assert_not_called()
    assert (saved().api_provider, saved().custom_base_url, saved().custom_model) == ("openai", "", "")


def test_invalid_base_url_is_explained_while_another_provider_is_saved(open_dialog, messages):
    store_keys("openai")
    dialog = open_dialog(tab_title="API")
    dialog.custom_base_url_edit.setText("not-a-url")

    dialog.save_button.click()

    assert dialog.isVisible()
    messages["warning"].assert_called_once_with(dialog, "Validation Error", "The Base URL for Custom is not valid.")


def test_failed_save_keeps_the_dialog_open_with_its_edits(open_dialog, messages, mocker):
    dialog = open_dialog()
    dialog.api_timeout_spin.setValue(45)
    mocker.patch.object(ConfigService, "_write_file", side_effect=OSError("disk full"))

    dialog.save_button.click()

    assert dialog.isVisible()
    assert dialog.api_timeout_spin.value() == 45
    messages["critical"].assert_called_once()


# --- API keys -------------------------------------------------------------------------


def test_typed_key_is_stored_and_an_emptied_one_removed(open_dialog, isolated_user_data):
    dialog = open_dialog()
    type_key(dialog, "openai", KEYS["openai"])
    dialog.save_button.click()
    assert isolated_user_data == {"openai_api_key": KEYS["openai"]}

    open_dialog()
    dialog.api_key_edits["openai"].clear()
    dialog.save_button.click()

    assert isolated_user_data == {}


@pytest.mark.parametrize(
    "answer, stored", [(QMessageBox.StandardButton.No, True), (QMessageBox.StandardButton.Yes, False)]
)
def test_delete_button_removes_the_key_only_when_confirmed(
    open_dialog, workers, messages, isolated_user_data, answer, stored
):
    store_keys("openai")
    messages["question"].return_value = answer
    dialog = open_dialog()
    workers.answer_models(["gpt-a"])

    dialog.delete_api_key_button.click()

    assert ("openai_api_key" in isolated_user_data) == stored
    assert dialog.api_key_edits["openai"].text() == (KEYS["openai"] if stored else "")
    assert items(dialog.model_combos["openai"]) == (["gpt-a"] if stored else [])
    assert items(dialog.vision_model_combos["openai"]) == (["gpt-a"] if stored else [])
    assert model_status(dialog) == (None if stored else "No API key configured")
    assert messages["information"].call_count == (0 if stored else 1)


def test_a_deleted_key_typed_again_is_saved(open_dialog, messages, isolated_user_data):
    store_keys("openai")
    messages["question"].return_value = QMessageBox.StandardButton.Yes
    dialog = open_dialog()
    dialog.delete_api_key_button.click()

    type_key(dialog, "openai", KEYS["openai"])
    dialog.save_button.click()

    assert isolated_user_data == {"openai_api_key": KEYS["openai"]}


def test_failed_deletion_keeps_the_key(open_dialog, messages, mocker):
    store_keys("openai")
    messages["question"].return_value = QMessageBox.StandardButton.Yes
    dialog = open_dialog()
    mocker.patch.object(keyring, "delete_password", side_effect=RuntimeError("locked"))

    dialog.delete_api_key_button.click()

    assert dialog.api_key_edits["openai"].text() == KEYS["openai"]
    messages["warning"].assert_called_once()
    messages["information"].assert_not_called()


# --- Model lists ------------------------------------------------------------------------


def test_outdated_model_list_is_ignored(open_dialog, workers):
    store_keys("openai", "google")
    dialog = open_dialog()
    choose(dialog.api_provider_combo, "google")

    workers.answer_models(["gpt-outdated"], number=0)
    assert not any(field_items(dialog).values())

    workers.answer_models(["gemini-current"], number=1)
    assert items(dialog.model_combos["google"]) == ["gemini-current"]


def test_model_list_arriving_after_the_key_was_deleted_is_ignored(open_dialog, workers, messages):
    store_keys("openai")
    messages["question"].return_value = QMessageBox.StandardButton.Yes
    dialog = open_dialog()
    dialog.delete_api_key_button.click()

    workers.answer_models(["gpt-late"])

    assert not any(field_items(dialog).values())
    assert model_status(dialog) == "No API key configured"


def test_failed_model_list_arriving_after_switching_to_deepl_is_ignored(open_dialog, workers):
    store_keys("openai")
    dialog = open_dialog()
    choose(dialog.api_provider_combo, "deepl")

    workers.answer_models([], "Failed to retrieve models list")

    assert model_status(dialog) is None


@pytest.mark.parametrize("picked", ["model-b", "not-in-the-list"])
@pytest.mark.parametrize("provider", ["openai", "google"])
def test_arriving_model_list_keeps_the_text_of_both_combos(open_dialog, workers, provider, picked):
    store_keys(provider)
    store(api_provider=provider)
    dialog = open_dialog()
    model, vision = dialog.model_combos[provider], dialog.vision_model_combos[provider]
    model.setEditText(picked)
    vision.setEditText("unsaved-vision")

    workers.answer_models(["model-a", "model-b"])

    for combo, text in ((model, picked), (vision, "unsaved-vision")):
        assert items(combo) == ["model-a", "model-b"]
        assert combo.currentText() == text
    assert model.currentIndex() == model.findText(picked)


def test_a_model_list_fills_only_the_fields_of_its_provider(open_dialog, workers):
    store_keys("openai", "google")
    dialog = open_dialog()
    workers.answer_models(["gpt-a"])

    choose(dialog.api_provider_combo, "google")
    workers.answer_models(["gemini-a"])

    assert field_items(dialog) == {
        "openai_model": ["gpt-a"],
        "openai_vision_model": ["gpt-a"],
        "google_model": ["gemini-a"],
        "google_vision_model": ["gemini-a"],
        "custom_model": [],
        "custom_vision_model": [],
    }


@pytest.mark.parametrize("typed, expected", [
    ("", "No API key configured"),
    (KEYS["google"], "Invalid API key format"),
])
def test_unusable_key_is_explained_and_requests_nothing(open_dialog, workers, qtbot, typed, expected):
    store_keys("openai")
    dialog = open_dialog()
    workers.answer_models(["gpt-a"])

    type_key(dialog, "openai", "x")
    qtbot.keyClick(dialog.api_key_edits["openai"], Qt.Key.Key_Backspace)
    QTest.keyClicks(dialog.api_key_edits["openai"], typed)
    qtbot.wait(700)

    assert model_status(dialog) == expected
    assert items(dialog.model_combos["openai"]) == []
    assert items(dialog.vision_model_combos["openai"]) == []
    assert len(workers.of(ModelListWorker)) == 1


@pytest.mark.parametrize("base_url, expected", [
    ("", "Enter a Base URL for Custom."),
    ("not-a-url", "The Base URL for Custom is not valid."),
])
def test_custom_base_url_problems_are_explained_and_request_nothing(open_dialog, workers, base_url, expected):
    store(api_provider="custom", custom_api_key="any-key", custom_model="my-model")
    dialog = open_dialog(tab_title="API")

    dialog.custom_base_url_edit.setText(base_url)
    choose(dialog.api_provider_combo, "openai")
    choose(dialog.api_provider_combo, "custom")

    assert model_status(dialog) == expected
    assert workers.of(ModelListWorker) == []


def test_typing_a_base_url_requests_nothing_until_test_api_is_clicked(open_dialog, workers, qtbot):
    store(
        api_provider="custom", custom_api_key="saved-key", custom_model="my-model",
        custom_base_url="https://openrouter.ai/api/v1",
    )
    dialog = open_dialog(tab_title="API")
    requested = len(workers.of(ModelListWorker))

    type_key(dialog, "custom", "typed-key")  # starts the pause timer of the key
    dialog.custom_base_url_edit.clear()
    QTest.keyClicks(dialog.custom_base_url_edit, "https://api.groq.co")  # a valid address, but not the final one
    qtbot.wait(700)
    QTest.keyClicks(dialog.custom_base_url_edit, "m/openai/v1")
    qtbot.wait(700)

    assert len(workers.of(ModelListWorker)) == requested
    assert model_status(dialog) == "Press Test API to load the models"

    dialog.test_api_button.click()

    assert len(workers.of(ModelListWorker)) == requested + 1
    worker = workers.of(ModelListWorker)[-1][0]
    assert (worker.temp_api_key, worker.temp_base_url) == ("typed-key", "https://api.groq.com/openai/v1")


def test_key_typed_just_before_the_base_url_requests_nothing(open_dialog, workers, qtbot):
    store(
        api_provider="custom", custom_api_key="saved-key", custom_model="my-model",
        custom_base_url="https://openrouter.ai/api/v1",
    )
    dialog = open_dialog(tab_title="API")
    requested = len(workers.of(ModelListWorker))

    type_key(dialog, "custom", "typed-key")
    dialog.custom_base_url_edit.end(False)
    QTest.keyClicks(dialog.custom_base_url_edit, "/v2")
    qtbot.wait(700)

    assert len(workers.of(ModelListWorker)) == requested


def test_list_of_the_previous_address_arriving_after_the_pause_is_ignored(open_dialog, workers, qtbot):
    store(
        api_provider="custom", custom_api_key="any-key", custom_model="my-model",
        custom_base_url="https://openrouter.ai/api/v1",
    )
    dialog = open_dialog(tab_title="API")
    dialog.custom_base_url_edit.end(False)
    QTest.keyClicks(dialog.custom_base_url_edit, "/v2")
    qtbot.wait(700)  # the pause: the list of the address before the edit is no longer wanted

    workers.answer_models(["old-model"])  # the list that was asked for the address before the edit

    assert items(dialog.model_combos["custom"]) == []
    assert model_status(dialog) == "Press Test API to load the models"


def test_new_base_url_gets_no_request_when_the_provider_is_switched_and_back(open_dialog, workers):
    store_keys("google")
    store(
        api_provider="custom", custom_api_key="saved-key", custom_model="my-model",
        custom_base_url="https://openrouter.ai/api/v1",
    )
    dialog = open_dialog(tab_title="API")
    requested = len(workers.of(ModelListWorker))

    dialog.custom_base_url_edit.clear()
    QTest.keyClicks(dialog.custom_base_url_edit, "https://api.groq.co")  # a valid address, but not the final one
    choose(dialog.api_provider_combo, "google")
    choose(dialog.api_provider_combo, "custom")

    assert [worker.provider for worker, _ in workers.of(ModelListWorker)[requested:]] == ["google"]
    assert model_status(dialog) == "Press Test API to load the models"


def test_new_base_url_gets_no_request_when_the_key_is_typed_and_paused(open_dialog, workers, qtbot):
    store(
        api_provider="custom", custom_api_key="saved-key", custom_model="my-model",
        custom_base_url="https://openrouter.ai/api/v1",
    )
    dialog = open_dialog(tab_title="API")
    requested = len(workers.of(ModelListWorker))

    dialog.custom_base_url_edit.clear()
    QTest.keyClicks(dialog.custom_base_url_edit, "https://api.groq.co")
    type_key(dialog, "custom", "typed-key")
    qtbot.wait(700)

    assert workers.of(ModelListWorker)[requested:] == []
    assert model_status(dialog) == "Press Test API to load the models"


def test_test_api_soon_after_typing_the_base_url_loads_one_list_and_keeps_it(open_dialog, workers, qtbot):
    store(
        api_provider="custom", custom_api_key="any-key", custom_model="my-model",
        custom_base_url="https://openrouter.ai/api/v1",
    )
    dialog = open_dialog(tab_title="API")
    requested = len(workers.of(ModelListWorker))

    dialog.custom_base_url_edit.clear()
    QTest.keyClicks(dialog.custom_base_url_edit, "https://api.groq.com/openai/v1")
    dialog.test_api_button.click()
    qtbot.wait(700)  # longer than the pause: the waiting timer must not ask for the list again

    assert len(workers.of(ModelListWorker)) == requested + 1
    workers.answer_models(["llama-a"])
    assert items(dialog.model_combos["custom"]) == ["llama-a"]


def test_saved_base_url_typed_again_loads_the_list_through_the_saved_client(open_dialog, workers, qtbot):
    store(
        api_provider="custom", custom_api_key="saved-key", custom_model="my-model",
        custom_base_url="https://openrouter.ai/api/v1",
    )
    dialog = open_dialog(tab_title="API")
    dialog.custom_base_url_edit.clear()
    QTest.keyClicks(dialog.custom_base_url_edit, "https://api.groq.com/openai/v1")
    qtbot.wait(700)
    assert model_status(dialog) == "Press Test API to load the models"
    requested = len(workers.of(ModelListWorker))

    dialog.custom_base_url_edit.clear()
    QTest.keyClicks(dialog.custom_base_url_edit, "https://openrouter.ai/api/v1")
    qtbot.waitUntil(lambda: len(workers.of(ModelListWorker)) == requested + 1, timeout=3000)

    worker = workers.of(ModelListWorker)[-1][0]
    assert (worker.temp_api_key, worker.temp_base_url) == (None, None)


def test_empty_model_list_is_explained_until_a_list_arrives(open_dialog, workers, qtbot):
    store_keys("openai")
    dialog = open_dialog()
    assert model_status(dialog) == "Loading models..."

    workers.answer_models([], "No models available")
    assert model_status(dialog) == "No models available"
    qtbot.waitUntil(lambda: dialog.model_status_label.x() == dialog.model_combos["openai"].x())

    dialog.test_api_button.click()
    workers.of(ApiTestWorker)[0][1](True, "")
    workers.answer_models(["gpt-a"])

    assert model_status(dialog) is None


def test_saved_key_is_not_passed_to_the_model_list_request(open_dialog, workers):
    store_keys("openai")

    open_dialog()

    assert workers.of(ModelListWorker)[0][0].temp_api_key is None


def test_typed_key_loads_the_list_after_a_pause(open_dialog, workers, qtbot):
    store_keys("openai")
    dialog = open_dialog()

    edit = dialog.api_key_edits["openai"]
    edit.setText(OTHER_OPENAI_KEY)

    for _ in range(8):  # typing goes on for longer than the pause
        QTest.keyClicks(edit, "y")
        qtbot.wait(100)

    assert len(workers.of(ModelListWorker)) == 1
    qtbot.waitUntil(lambda: len(workers.of(ModelListWorker)) == 2, timeout=3000)
    qtbot.wait(700)

    assert len(workers.of(ModelListWorker)) == 2
    assert workers.of(ModelListWorker)[1][0].temp_api_key == OTHER_OPENAI_KEY + "y" * 8


# --- API test ---------------------------------------------------------------------------


def test_api_test_uses_the_deepl_plan_of_the_form(open_dialog, workers):
    store(api_provider="deepl", deepl_api_key=KEYS["deepl"], deepl_plan="free")
    dialog = open_dialog()
    dialog.deepl_plan_combo.setCurrentText("pro")

    dialog.test_api_button.click()

    worker = workers.of(ApiTestWorker)[0][0]
    assert (worker.provider, worker.api_key, worker.deepl_plan) == ("deepl", KEYS["deepl"], "pro")


def test_api_test_of_custom_provider_uses_the_typed_base_url_and_model(open_dialog, workers):
    store(
        api_provider="custom", custom_api_key="any-key", custom_model="my-model",
        custom_base_url="https://saved.example.test/v1",
    )
    dialog = open_dialog(tab_title="API")
    dialog.custom_base_url_edit.setText("https://typed.example.test/v1")

    dialog.test_api_button.click()

    worker = workers.of(ApiTestWorker)[0][0]
    assert (worker.provider, worker.api_key, worker.base_url, worker.model) == (
        "custom", "any-key", "https://typed.example.test/v1", "my-model"
    )
    # The key is the saved one, but the list must not come from the saved address
    models = workers.of(ModelListWorker)[-1][0]
    assert (models.temp_api_key, models.temp_base_url) == ("any-key", "https://typed.example.test/v1")


@pytest.mark.parametrize("base_url, reason", [
    ("", "Enter a Base URL for Custom."),
    ("not-a-url", "The Base URL for Custom is not valid."),
])
def test_api_test_of_custom_provider_needs_a_valid_base_url(open_dialog, workers, messages, base_url, reason):
    store(api_provider="custom", custom_api_key="any-key", custom_model="my-model")
    dialog = open_dialog(tab_title="API")
    dialog.custom_base_url_edit.setText(base_url)
    requested = len(workers.of(ModelListWorker))

    dialog.test_api_button.click()

    assert workers.of(ApiTestWorker) == []
    assert len(workers.of(ModelListWorker)) == requested
    messages["warning"].assert_called_once_with(dialog, "Validation Error", reason)


def test_api_test_of_custom_provider_needs_a_model_and_asks_for_the_list_at_the_click(open_dialog, workers, messages):
    store(api_provider="custom", custom_api_key="any-key", custom_base_url="https://typed.example.test/v1")
    dialog = open_dialog(tab_title="API")
    requested = len(workers.of(ModelListWorker))

    dialog.test_api_button.click()

    assert workers.of(ApiTestWorker) == []
    assert len(workers.of(ModelListWorker)) == requested + 1
    messages["warning"].assert_called_once_with(
        dialog, "Validation Error", "Choose or type a model for Custom, then click Test API again."
    )


@pytest.mark.parametrize("provider, typed, reason", [
    ("openai", "", "Please enter an API key."),
    ("openai", KEYS["google"], "OpenAI API keys begin with 'sk-'."),
    ("google", KEYS["openai"], "Google API keys begin with 'AQ.' or 'AIza'."),
    ("deepl", KEYS["google"], "DeepL API keys look like "),
])
def test_api_test_without_a_usable_key_says_why(open_dialog, workers, messages, provider, typed, reason):
    store(api_provider=provider)
    dialog = open_dialog()
    dialog.api_key_edits[provider].setText(typed)

    dialog.test_api_button.click()

    assert workers.of(ApiTestWorker) == []
    assert reason in messages["warning"].call_args.args[2]
    assert dialog.test_api_button.isEnabled()


@pytest.mark.parametrize("success, box", [(True, "information"), (False, "warning")])
def test_api_test_button_is_disabled_while_testing(open_dialog, workers, messages, success, box):
    store_keys("openai")
    dialog = open_dialog()

    dialog.test_api_button.click()
    assert not dialog.test_api_button.isEnabled()
    assert dialog.test_api_button.text() == "Testing..."

    workers.of(ApiTestWorker)[0][1](success, "" if success else "quota exceeded")

    assert dialog.test_api_button.isEnabled()
    assert dialog.test_api_button.text() == "Test API"
    messages[box].assert_called_once()
    if not success:
        assert "quota exceeded" in messages[box].call_args.args[2]


def test_provider_switched_during_the_api_test_requests_no_list_at_its_end(open_dialog, workers):
    store_keys("openai", "google")
    dialog = open_dialog()
    dialog.test_api_button.click()
    choose(dialog.api_provider_combo, "google")
    requested = len(workers.of(ModelListWorker))

    workers.of(ApiTestWorker)[0][1](True, "")

    assert len(workers.of(ModelListWorker)) == requested


# --- Changes made elsewhere -----------------------------------------------------------


def test_open_dialog_follows_auto_swap_and_provider_changed_elsewhere(open_dialog):
    store(auto_swap_en_ru=True)
    dialog = open_dialog(tab_title="API")

    store(auto_swap_en_ru=False)
    store(api_provider="google")

    assert not dialog.ocr_auto_swap_checkbox.isChecked()
    assert dialog.api_provider_combo.currentData() == "google"
    assert dialog.api_key_edits["google"].isVisible()

    dialog.ocr_auto_swap_checkbox.setChecked(True)
    choose(dialog.api_provider_combo, "openai")
    dialog.save_button.click()

    assert saved().auto_swap_en_ru is True
    assert saved().api_provider == "openai"


def test_hidden_dialog_requests_nothing_when_the_provider_changes_elsewhere(open_dialog, workers):
    store_keys("openai", "google")
    dialog = open_dialog()
    dialog.cancel_button.click()

    store(api_provider="google")

    assert len(workers.of(ModelListWorker)) == 1

    open_dialog()

    assert len(workers.of(ModelListWorker)) == 2  # one for the opening, none left over from the change


# --- Stylist table ------------------------------------------------------------------------

STYLES = [{"name": "One", "prompt": "first"}, {"name": "Two", "prompt": "second"}, {"name": "Three", "prompt": "third"}]
NEW_STYLE = {"name": "New Style", "prompt": "Describe how to rewrite the text. Only return the rewritten text."}


def add_style(dialog):
    dialog.add_style_btn.click()


def edit_style(dialog):
    dialog.styles_table.item(1, 1).setText("rewritten")


def delete_first_two_styles(dialog):
    dialog.styles_table.setRangeSelected(QTableWidgetSelectionRange(0, 0, 1, 1), True)
    dialog.del_style_btn.click()


def blank_a_name_and_a_prompt(dialog):
    dialog.styles_table.item(0, 0).setText("  ")
    dialog.styles_table.item(1, 1).setText("")


def reset_styles(dialog):
    dialog.reset_style_btn.click()


@pytest.mark.parametrize(
    "action, expected",
    [
        (add_style, [*STYLES, NEW_STYLE]),
        (edit_style, [STYLES[0], {"name": "Two", "prompt": "rewritten"}, STYLES[2]]),
        (delete_first_two_styles, [STYLES[2]]),
        (blank_a_name_and_a_prompt, [STYLES[2]]),
        (reset_styles, Settings().text_styles),
    ],
)
def test_stylist_table_change_is_saved(open_dialog, action, expected):
    store(text_styles=STYLES)
    dialog = open_dialog(tab_title="Stylist")

    action(dialog)
    dialog.save_button.click()

    assert saved().text_styles == expected


# --- Updates ------------------------------------------------------------------------------


def check_for_updates(dialog, workers, answer, error=""):
    dialog.update_button.click()
    assert not dialog.update_button.isEnabled()
    workers.of(UpdateCheckWorker)[0][1](answer, error)


@pytest.mark.parametrize(
    "error, box, said", [("", "information", "latest version"), ("no network", "warning", "no network")]
)
def test_update_check_without_an_update_says_why(open_dialog, workers, messages, error, box, said):
    dialog = open_dialog()

    check_for_updates(dialog, workers, None, error)

    assert said in messages[box].call_args.args[2]
    assert dialog.update_button.isEnabled()
    assert dialog.update_button.text() == "Check for updates"


def test_accepted_update_is_downloaded_and_restarts_the_app(open_dialog, workers, messages, ui):
    messages["question"].return_value = QMessageBox.StandardButton.Yes
    dialog = open_dialog()

    check_for_updates(dialog, workers, UPDATE)

    worker, on_finished = workers.of(UpdateDownloadWorker)[0]
    assert worker.update == UPDATE
    assert not dialog.update_button.isEnabled()
    on_finished(True, "")
    ui.app.restart_for_update.assert_called_once_with()


def test_declined_update_is_not_downloaded(open_dialog, workers, messages):
    messages["question"].return_value = QMessageBox.StandardButton.No
    dialog = open_dialog()

    check_for_updates(dialog, workers, UPDATE)

    assert workers.of(UpdateDownloadWorker) == []
    assert dialog.update_button.isEnabled()


def test_failed_update_download_offers_a_manual_link_without_restart(open_dialog, workers, messages, ui):
    messages["question"].return_value = QMessageBox.StandardButton.Yes
    dialog = open_dialog()
    check_for_updates(dialog, workers, UPDATE)

    workers.of(UpdateDownloadWorker)[0][1](False, "Permission denied: <exe>")

    ui.app.restart_for_update.assert_not_called()
    assert dialog.update_button.isEnabled()
    text = messages["warning"].call_args.args[2]
    assert "&lt;exe&gt;" in text
    assert RELEASES_PAGE in text
