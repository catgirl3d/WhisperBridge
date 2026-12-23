"""
Application settings: in-memory state, storage and change notifications.

Settings live in ~/.whisperbridge/settings.json, API keys only in the system keyring.
"""

import json
import os
from pathlib import Path
from typing import Any, Dict, Optional
from weakref import WeakSet

import keyring
from keyring.errors import PasswordDeleteError
from loguru import logger
from pydantic import ValidationError

from ..core.config import BUILD_OCR_ENABLED, Settings, ensure_config_dir
from ..core.provider_catalog import get_supported_provider_values

KEYRING_SERVICE = "whisperbridge"
API_KEY_FIELDS = tuple(f"{provider}_api_key" for provider in get_supported_provider_values())

# API clients capture these values when they are created
API_CLIENT_FIELDS = {"api_provider", "api_timeout", "deepl_plan", *API_KEY_FIELDS}


class SettingsObserver:
    """Base class for settings observers."""

    def on_settings_changed(self, key: str, old_value: Any, new_value: Any):
        """Called after a setting value has been changed and saved."""


class ConfigService:
    """Single owner of the application settings.

    Settings are changed only from the UI thread. The model is replaced on every
    change and never mutated, so other threads can read it at any time.
    """

    def __init__(self):
        self._settings: Optional[Settings] = None
        self._observers: WeakSet[SettingsObserver] = WeakSet()

    def add_observer(self, observer: SettingsObserver):
        """Add an observer for settings changes."""
        self._observers.add(observer)

    def get_settings(self) -> Settings:
        """Get current settings, loading them on first use."""
        if self._settings is None:
            self._settings = self._load()
        return self._settings

    def get_setting(self, key: str) -> Any:
        """Get a single setting, or None if there is no such setting."""
        return getattr(self.get_settings(), key, None)

    def set_setting(self, key: str, value: Any) -> bool:
        """Change and save a single setting."""
        return self.update_settings({key: value})

    def update_settings(self, updates: Dict[str, Any]) -> bool:
        """Validate, save and apply changes. On failure nothing changes in memory."""
        old = self.get_settings()
        try:
            new = Settings.model_validate({**old.model_dump(), **updates})
            # Only the keys named in this update: a key we failed to read must survive other saves
            for name in API_KEY_FIELDS:
                if name in updates:
                    self._store_api_key(name, getattr(new, name))
            self._write_file(new)
        except Exception as e:
            logger.error(f"Failed to save settings {sorted(updates)}: {self._describe(e)}")
            return False

        self._settings = new
        changed = [name for name in Settings.model_fields if getattr(old, name) != getattr(new, name)]
        logger.info(f"Settings saved, changed: {changed}")
        self._apply_changes(changed, old, new)
        return True

    def _apply_changes(self, changed: list, old: Settings, new: Settings):
        """Bring the running app in line with the saved settings."""
        if API_CLIENT_FIELDS.intersection(changed):
            from ..core.api_manager import get_api_manager  # circular import

            get_api_manager().reinitialize()

        if "log_level" in changed:
            from ..core.logger import setup_logging  # circular import

            setup_logging(self)

        for name in changed:
            for observer in list(self._observers):
                try:
                    observer.on_settings_changed(name, getattr(old, name), getattr(new, name))
                except Exception as e:
                    logger.warning(f"Settings observer {type(observer).__name__} failed on '{name}': {e}")

    # --- Storage ---------------------------------------------------------------

    @staticmethod
    def _settings_file() -> Path:
        return ensure_config_dir() / "settings.json"

    def _load(self) -> Settings:
        data = self._read_file()

        # Versions up to 1.2.7 stored this option under the name of the removed main window
        if "auto_copy_translated_main_window" in data:
            data.setdefault("auto_copy_translated_overlay", data.pop("auto_copy_translated_main_window"))

        keys_in_file = [name for name in API_KEY_FIELDS if data.pop(name, None)]
        for name in API_KEY_FIELDS:
            api_key = self._load_api_key(name)
            if api_key:
                data[name] = api_key

        if not BUILD_OCR_ENABLED:
            data["ocr_enabled"] = False

        try:
            settings = Settings(**data)
        except ValidationError as e:
            # Reset only the values that are not valid, keep everything else
            invalid = {error["loc"][0] for error in e.errors()}
            logger.error(f"Invalid settings were reset to defaults: {sorted(invalid)}")
            defaults = {name: Settings.model_fields[name].get_default(call_default_factory=True) for name in invalid}
            settings = Settings(**{**data, **defaults})

        if keys_in_file:
            logger.warning(f"Removing API keys from settings.json, they belong in the keyring: {keys_in_file}")
            try:
                self._write_file(settings)
            except OSError as e:
                logger.error(f"Failed to remove API keys from settings.json: {e}")

        logger.info("Settings loaded")
        return settings

    def _read_file(self) -> Dict[str, Any]:
        path = self._settings_file()
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))  # Notepad may add a BOM
            if not isinstance(data, dict):
                raise ValueError("not a JSON object")
            return data
        except FileNotFoundError:
            return {}
        except ValueError as e:  # includes JSON and text decoding errors
            backup = path.with_name("settings.json.broken")
            os.replace(path, backup)
            logger.error(f"settings.json is damaged, using defaults. The old file is kept as {backup}: {e}")
            return {}

    def _write_file(self, settings: Settings):
        """Write the file in one step, so an interrupted write cannot damage the existing one."""
        path = self._settings_file()
        temp_path = path.with_name("settings.json.tmp")
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump(settings.model_dump(exclude=set(API_KEY_FIELDS)), f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, path)

    @staticmethod
    def _load_api_key(name: str) -> Optional[str]:
        try:
            return keyring.get_password(KEYRING_SERVICE, name)
        except Exception as e:
            logger.error(f"Failed to read '{name}' from the keyring: {e}")
            return None

    @staticmethod
    def _store_api_key(name: str, value: Optional[str]):
        if value:
            keyring.set_password(KEYRING_SERVICE, name, value)
            return
        try:
            keyring.delete_password(KEYRING_SERVICE, name)
        except PasswordDeleteError:
            pass  # There was no stored key

    @staticmethod
    def _describe(error: Exception) -> str:
        """Describe an error without pydantic's echo of the input, which may be an API key."""
        if isinstance(error, ValidationError):
            return "; ".join(f"{e['loc'][0]}: {e['msg']}" for e in error.errors())
        return str(error)


# Global config service instance
config_service = ConfigService()
