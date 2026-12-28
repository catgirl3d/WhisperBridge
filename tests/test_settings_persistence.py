"""Tests for loading, saving and announcing settings. Storage is isolated in conftest.py."""

import io
import json
import os
import sys
from unittest.mock import Mock

import keyring
import pytest
from loguru import logger

from whisperbridge.core import logger as logger_module
from whisperbridge.core.config import Settings
from whisperbridge.services.config_service import ConfigService, SettingsObserver


@pytest.fixture
def stored_keys(isolated_user_data):
    isolated_user_data.update(openai_api_key="sk-stored", deepl_api_key="deepl-stored")
    return isolated_user_data


@pytest.fixture
def settings_file():
    from whisperbridge.core import config

    return config.ensure_config_dir() / "settings.json"


@pytest.fixture
def api_manager(mocker):
    return mocker.patch("whisperbridge.core.api_manager.get_api_manager").return_value


def _saved(settings_file):
    return json.loads(settings_file.read_text(encoding="utf-8"))


# --- Loading ---------------------------------------------------------------------


def test_first_start_uses_defaults_without_any_file(settings_file):
    assert ConfigService().get_settings() == Settings()
    assert not settings_file.exists()


def test_saved_settings_survive_restart(settings_file):
    assert ConfigService().update_settings({"translate_hotkey": "ctrl+alt+x", "system_prompt": "Переведи"})

    restarted = ConfigService()

    assert restarted.get_setting("translate_hotkey") == "ctrl+alt+x"
    assert restarted.get_setting("system_prompt") == "Переведи"


def test_invalid_value_resets_only_its_own_field(settings_file, stored_keys):
    settings_file.write_text(json.dumps({"translate_hotkey": "ctrl+alt+x", "api_timeout": 9999, "theme": None}), encoding="utf-8")
    config = ConfigService()

    assert config.get_setting("translate_hotkey") == "ctrl+alt+x"
    assert config.get_setting("openai_api_key") == "sk-stored"
    assert config.get_setting("api_timeout") == Settings().api_timeout
    assert config.get_setting("theme") == Settings().theme

    assert config.update_settings({"show_notifications": False})
    assert _saved(settings_file)["translate_hotkey"] == "ctrl+alt+x"
    assert stored_keys == {"openai_api_key": "sk-stored", "deepl_api_key": "deepl-stored"}


@pytest.mark.parametrize("content", ['{"translate_hotkey": "ctrl+al', "", "[1, 2]"])
def test_damaged_file_is_kept_aside_and_api_keys_survive(settings_file, stored_keys, content):
    settings_file.write_text(content, encoding="utf-8")
    config = ConfigService()

    assert config.get_setting("translate_hotkey") == Settings().translate_hotkey
    assert config.get_setting("openai_api_key") == "sk-stored"
    assert settings_file.with_name("settings.json.broken").read_text(encoding="utf-8") == content

    assert config.update_settings({"show_notifications": False})
    assert stored_keys == {"openai_api_key": "sk-stored", "deepl_api_key": "deepl-stored"}


def test_file_with_bom_is_not_treated_as_damaged(settings_file):
    settings_file.write_text(json.dumps({"translate_hotkey": "ctrl+alt+x"}), encoding="utf-8-sig")

    assert ConfigService().get_setting("translate_hotkey") == "ctrl+alt+x"


def test_settings_written_by_older_versions_are_loaded(settings_file):
    settings_file.write_text(
        json.dumps({
            "version": "1.2.1",
            "auto_copy_translated_main_window": True,  # renamed after 1.2.7
            "llm_temperature_translation": 0.2,  # removed
            "openai_reasoning_effort": "auto",  # renamed value
            "translator_font_size": 17,
            "deepl_identifier": "deepl-translate",  # removed
            "ocr_enabled": False,  # removed
        }),
        encoding="utf-8",
    )

    settings = ConfigService().get_settings()

    assert settings.auto_copy_translated_overlay is True
    assert settings.openai_reasoning_effort == "not_set"
    assert settings.translator_font_size == 17


def test_removed_reasoning_effort_does_not_reset_the_settings(settings_file):
    settings_file.write_text(json.dumps({"openai_reasoning_effort": "minimal", "translator_font_size": 17}), encoding="utf-8")

    settings = ConfigService().get_settings()

    assert (settings.openai_reasoning_effort, settings.translator_font_size) == ("low", 17)


def test_api_keys_in_json_are_ignored_and_erased_from_disk(settings_file, stored_keys):
    settings_file.write_text(json.dumps({"openai_api_key": "sk-plaintext", "translate_hotkey": "ctrl+alt+x"}), encoding="utf-8")

    settings = ConfigService().get_settings()

    assert settings.openai_api_key == "sk-stored"
    assert "sk-plaintext" not in settings_file.read_text(encoding="utf-8")
    assert _saved(settings_file)["translate_hotkey"] == "ctrl+alt+x"


# --- Saving ----------------------------------------------------------------------


def test_new_api_key_goes_to_keyring_and_never_to_json(settings_file, stored_keys, api_manager):
    config = ConfigService()

    assert config.update_settings({"google_api_key": "AIza-new", "theme": "dark"})

    assert stored_keys["google_api_key"] == "AIza-new"
    assert config.get_setting("google_api_key") == "AIza-new"
    assert not [name for name in _saved(settings_file) if name.endswith("_api_key")]


def test_api_key_that_could_not_be_read_is_not_deleted_by_other_saves(stored_keys, monkeypatch):
    with monkeypatch.context() as broken:
        broken.setattr(keyring, "get_password", Mock(side_effect=OSError("vault is locked")))
        config = ConfigService()
        assert config.get_setting("openai_api_key") is None

    assert config.update_settings({"theme": "dark"})

    assert stored_keys["openai_api_key"] == "sk-stored"


def test_deleting_api_key_removes_only_that_key(stored_keys, api_manager):
    config = ConfigService()

    assert config.set_setting("openai_api_key", None)
    assert config.set_setting("openai_api_key", None)  # already gone, still not an error

    assert stored_keys == {"deepl_api_key": "deepl-stored"}
    assert not config.get_setting("openai_api_key")


def test_failed_api_key_deletion_is_reported(stored_keys, api_manager, monkeypatch):
    monkeypatch.setattr(keyring, "delete_password", Mock(side_effect=OSError("access denied")))
    config = ConfigService()

    assert not config.set_setting("openai_api_key", None)

    assert config.get_setting("openai_api_key") == "sk-stored"


def test_interrupted_write_keeps_previous_file_and_memory(settings_file, monkeypatch):
    config = ConfigService()
    assert config.set_setting("translate_hotkey", "ctrl+alt+x")
    before = settings_file.read_text(encoding="utf-8")
    observer = RecordingObserver()
    config.add_observer(observer)
    monkeypatch.setattr(os, "replace", Mock(side_effect=OSError("disk error")))

    assert not config.set_setting("translate_hotkey", "ctrl+alt+y")

    assert settings_file.read_text(encoding="utf-8") == before
    assert config.get_setting("translate_hotkey") == "ctrl+alt+x"
    assert observer.changes == []


def test_invalid_update_is_rejected_as_a_whole(settings_file):
    config = ConfigService()

    assert not config.update_settings({"theme": "dark", "api_timeout": 9999})

    assert config.get_settings() == Settings()
    assert not settings_file.exists()


def test_rejected_update_does_not_log_the_api_key(loguru_caplog):
    assert not ConfigService().update_settings({"openai_api_key": ["sk-secret"]})

    assert "openai_api_key" in loguru_caplog.text
    assert "sk-secret" not in loguru_caplog.text


# --- Announcing changes ------------------------------------------------------------


class RecordingObserver(SettingsObserver):
    def __init__(self):
        self.changes = []

    def on_settings_changed(self, key, old_value, new_value):
        self.changes.append((key, old_value, new_value))


def test_observers_get_canonical_values_of_changed_settings_only(settings_file):
    config = ConfigService()
    observer = RecordingObserver()
    config.add_observer(observer)

    assert config.update_settings({"translator_font_size": 99, "theme": Settings().theme})

    assert observer.changes == [("translator_font_size", 9, 32)]  # clamped by the model
    assert config.get_setting("translator_font_size") == 32
    assert _saved(settings_file)["translator_font_size"] == 32


def test_failing_observer_does_not_affect_the_others():
    class FailingObserver(SettingsObserver):
        def on_settings_changed(self, key, old_value, new_value):
            raise RuntimeError("boom")

    config = ConfigService()
    failing, recording = FailingObserver(), RecordingObserver()
    config.add_observer(failing)
    config.add_observer(recording)

    assert config.set_setting("theme", "dark")

    assert recording.changes == [("theme", "light", "dark")]


@pytest.mark.parametrize(
    "updates, expected_calls",
    [
        ({"api_provider": "google"}, 0),  # the clients of all providers stay
        ({"openai_api_key": "sk-new", "deepl_plan": "pro", "api_timeout": 45}, 1),  # once per save, not per field
        ({"api_timeout": 45}, 1),  # clients keep the timeout they were created with
        ({"theme": "dark"}, 0),
    ],
)
def test_api_clients_are_reset_only_when_their_settings_change(api_manager, updates, expected_calls):
    assert ConfigService().update_settings(updates)

    assert api_manager.reset.call_count == expected_calls


def test_config_directory_is_created_on_demand():
    from whisperbridge.core import config

    assert not config.get_config_path().exists()

    assert ConfigService().set_setting("theme", "dark")

    assert (config.get_config_path() / "settings.json").is_file()


def test_problems_found_while_loading_settings_reach_the_log_file(settings_file, tmp_path, monkeypatch):
    """Logging is configured from the settings, so they are first read before any log sink exists."""
    monkeypatch.setattr(logger_module, "get_log_path", lambda: tmp_path)
    settings_file.write_text("{broken", encoding="utf-8")

    logger_module.setup_logging(ConfigService())
    logger.remove()  # flush and close the file

    assert "settings.json is damaged" in (tmp_path / "whisperbridge.log").read_text(encoding="utf-8")


def test_unhandled_exception_reaches_both_logs_without_api_keys(tmp_path, monkeypatch):
    """Tracebacks must not print variables, and braces in the text must not break the logger."""
    import main

    monkeypatch.setattr(logger_module, "get_log_path", lambda: tmp_path)
    monkeypatch.setattr(main, "_get_crash_log_path", lambda: tmp_path / "crash.log")
    console = io.StringIO()
    monkeypatch.setattr(sys, "stderr", console)
    config_service = ConfigService()
    config_service.set_setting("log_to_file", True)
    logger_module.setup_logging(config_service)

    def send_request(api_key):
        raise RuntimeError("Error code: 401 - {'error': 'denied'}", len(api_key))

    try:
        send_request("sk-" + "secret" * 8)
    except RuntimeError:
        main.log_unhandled(*sys.exc_info())
    logger.remove()  # flush and close the file

    for text in (
        console.getvalue(),
        (tmp_path / "whisperbridge.log").read_text(encoding="utf-8"),
        (tmp_path / "crash.log").read_text(encoding="utf-8"),
    ):
        assert "send_request" in text
        assert "Error code: 401 - {'error': 'denied'}" in text
        assert "secretsecret" not in text


def test_app_still_starts_when_api_keys_cannot_be_erased_from_json(settings_file, stored_keys, monkeypatch):
    settings_file.write_text(json.dumps({"openai_api_key": "sk-plaintext", "theme": "dark"}), encoding="utf-8")
    monkeypatch.setattr(os, "replace", Mock(side_effect=PermissionError("read-only")))

    assert ConfigService().get_setting("theme") == "dark"
