from types import ModuleType, SimpleNamespace
from unittest.mock import call

from whisperbridge.core.api_manager.errors import APIError, APIErrorType
from whisperbridge.services.copy_translate_service import CopyTranslateService
from whisperbridge.services.translation_service import TranslationService
from whisperbridge.utils.translation_utils import TranslationResponse

NOT_CONFIGURED = APIError(APIErrorType.UNKNOWN, "Translation service not configured")


def _make_get_setting(values):
    def _get_setting(key):
        value = values.get(key)
        if isinstance(value, Exception):
            raise value
        return value

    return _get_setting


def _patch_copy_environment(mocker):
    controller = mocker.Mock(name="controller")
    c_key = object()
    ctrl_key = "ctrl"

    keyboard_module = ModuleType("pynput.keyboard")
    setattr(keyboard_module, "Controller", mocker.Mock(return_value=controller))
    setattr(keyboard_module, "Key", SimpleNamespace(ctrl=ctrl_key))
    setattr(keyboard_module, "KeyCode", SimpleNamespace(from_vk=mocker.Mock(return_value=c_key)))

    pynput_module = ModuleType("pynput")
    setattr(pynput_module, "__path__", [])
    setattr(pynput_module, "keyboard", keyboard_module)

    keyboard_utils_module = ModuleType("whisperbridge.utils.keyboard_utils")
    setattr(keyboard_utils_module, "WIN_VK_MAP", {"c": 170})

    mocker.patch.dict(
        "sys.modules",
        {
            "pynput": pynput_module,
            "pynput.keyboard": keyboard_module,
            "whisperbridge.utils.keyboard_utils": keyboard_utils_module,
        },
    )
    mocker.patch("time.sleep", return_value=None)
    mocker.patch("platform.system", return_value="linux")

    return SimpleNamespace(
        controller=controller,
        c_key=c_key,
        ctrl_key=ctrl_key,
        from_vk=keyboard_module.KeyCode.from_vk,
    )


def _build_service(qapp, mocker):
    patched = _patch_copy_environment(mocker)

    paste = mocker.patch(
        "whisperbridge.services.copy_translate_service.pyperclip.paste",
        return_value="",
    )
    config_service = mocker.Mock()
    config_service.get_settings.return_value = SimpleNamespace(
        auto_swap_en_ru=False,
        ui_source_language="auto",
        ui_target_language="uk",
    )
    translation_service = mocker.Mock(spec=TranslationService)
    hotkey_service = mocker.Mock()
    logger = mocker.Mock()
    notification_service = mocker.Mock()

    service = CopyTranslateService(
        config_service=config_service,
        translation_service=translation_service,
        hotkey_service=hotkey_service,
        debug_logger=logger,
    )
    service._notification_service = notification_service

    emitted = []
    service.result_ready.connect(
        lambda original, translated, auto_copy, error: emitted.append((original, translated, auto_copy, error))
    )

    return SimpleNamespace(
        service=service,
        paste=paste,
        config_service=config_service,
        translation_service=translation_service,
        hotkey_service=hotkey_service,
        logger=logger,
        notification_service=notification_service,
        emitted=emitted,
        controller=patched.controller,
        c_key=patched.c_key,
        ctrl_key=patched.ctrl_key,
        from_vk=patched.from_vk,
    )


def test_run_emits_original_text_when_translation_is_unavailable(qapp, mocker):
    ctx = _build_service(qapp, mocker)
    ctx.translation_service.is_available = False
    ctx.paste.side_effect = ["old text", "selected text"]
    ctx.config_service.get_setting.side_effect = _make_get_setting(
        {
            "clipboard_poll_timeout_ms": 200,
        }
    )

    ctx.service.run()

    assert ctx.emitted == [("selected text", "", False, NOT_CONFIGURED)]
    ctx.translation_service.detect_language_sync.assert_not_called()
    ctx.translation_service.translate_text.assert_not_called()
    assert ctx.hotkey_service.set_paused.call_args_list == [call(True), call(False)]
    ctx.notification_service.info.assert_not_called()
    ctx.notification_service.warning.assert_not_called()
    ctx.notification_service.error.assert_not_called()


def test_run_continues_after_clipboard_poll_read_error(qapp, mocker):
    ctx = _build_service(qapp, mocker)
    ctx.translation_service.is_available = False
    ctx.paste.side_effect = ["old text", RuntimeError("clipboard busy"), "selected text"]
    ctx.config_service.get_setting.side_effect = _make_get_setting(
        {
            "clipboard_poll_timeout_ms": 200,
        }
    )

    ctx.service.run()

    assert ctx.emitted == [("selected text", "", False, NOT_CONFIGURED)]
    assert ctx.paste.call_count == 3
    ctx.notification_service.error.assert_not_called()


def test_run_continues_after_initial_clipboard_read_error(qapp, mocker):
    ctx = _build_service(qapp, mocker)
    ctx.translation_service.is_available = False
    ctx.paste.side_effect = [RuntimeError("clipboard busy"), "selected text"]
    ctx.config_service.get_setting.side_effect = _make_get_setting(
        {
            "clipboard_poll_timeout_ms": 200,
        }
    )

    ctx.service.run()

    assert ctx.emitted == [("selected text", "", False, NOT_CONFIGURED)]
    assert ctx.paste.call_count == 2
    ctx.notification_service.error.assert_not_called()


def test_run_translates_with_auto_swap_and_auto_copy(qapp, mocker):
    ctx = _build_service(qapp, mocker)
    ctx.translation_service.is_available = True
    ctx.paste.side_effect = ["old text", "selected text"]
    ctx.config_service.get_setting.side_effect = _make_get_setting(
        {
            "clipboard_poll_timeout_ms": 200,
            "auto_copy_translated": True,
        }
    )
    ctx.config_service.get_settings.return_value = SimpleNamespace(
        auto_swap_en_ru=True,
        ui_source_language="auto",
        ui_target_language="uk",
    )
    ctx.translation_service.translate_text.return_value = TranslationResponse(success=True, translated_text="Привіт")

    ctx.service.run()

    ctx.translation_service.detect_language_sync.assert_not_called()
    ctx.translation_service.translate_text.assert_called_once_with(
        "selected text",
        ui_source_lang="auto",
        ui_target_lang="uk",
    )
    assert ctx.emitted == [("selected text", "Привіт", True, None)]
    assert ctx.controller.method_calls == [
        call.press(ctx.ctrl_key),
        call.press(ctx.c_key),
        call.release(ctx.c_key),
        call.release(ctx.ctrl_key),
    ]
    ctx.from_vk.assert_called_once_with(170)
    assert ctx.hotkey_service.set_paused.call_args_list == [call(True), call(False)]
    ctx.notification_service.info.assert_called_once_with("Translating...", "WhisperBridge")
    ctx.notification_service.warning.assert_not_called()
    ctx.notification_service.error.assert_not_called()


def test_run_translates_and_emits_result_without_auto_copy(qapp, mocker):
    ctx = _build_service(qapp, mocker)
    ctx.translation_service.is_available = True
    ctx.paste.side_effect = ["old text", "selected text"]
    ctx.config_service.get_setting.side_effect = _make_get_setting(
        {
            "clipboard_poll_timeout_ms": 200,
        }
    )
    ctx.translation_service.translate_text.return_value = TranslationResponse(
        success=True, translated_text="Переклад"
    )

    ctx.service.run()

    ctx.translation_service.translate_text.assert_called_once_with(
        "selected text",
        ui_source_lang="auto",
        ui_target_lang="uk",
    )
    assert ctx.emitted == [("selected text", "Переклад", False, None)]


def test_run_never_stringifies_failed_translation_response(qapp, mocker):
    """A failed TranslationResponse must not leak its repr into the overlay."""
    ctx = _build_service(qapp, mocker)
    ctx.paste.side_effect = ["old text", "selected text"]
    ctx.config_service.get_setting.side_effect = _make_get_setting(
        {
            "clipboard_poll_timeout_ms": 200,
        }
    )
    ctx.translation_service.translate_text.return_value = TranslationResponse(
        success=False,
        error=APIError(APIErrorType.AUTHENTICATION, "invalid api key"),
    )

    ctx.service.run()

    assert ctx.emitted == [("selected text", "", False, APIError(APIErrorType.AUTHENTICATION, "invalid api key"))]


def test_run_reports_copy_simulation_error_without_result_and_resumes_hotkeys(qapp, mocker):
    """A controller failure emits no result, reports the exception, and resumes hotkeys."""
    ctx = _build_service(qapp, mocker)
    ctx.paste.return_value = "old text"
    ctx.controller.press.side_effect = RuntimeError("controller failed")

    ctx.service.run()

    assert ctx.emitted == []
    ctx.translation_service.detect_language_sync.assert_not_called()
    ctx.translation_service.translate_text.assert_not_called()
    ctx.notification_service.error.assert_called_once_with(
        "Copy-translate copy simulation failed: controller failed",
        "WhisperBridge",
    )
    assert ctx.hotkey_service.set_paused.call_args_list == [call(True), call(False)]


def test_run_reports_config_error_without_result_and_resumes_hotkeys(qapp, mocker):
    """A settings read failure emits no result, reports the error, and resumes hotkeys."""
    ctx = _build_service(qapp, mocker)
    ctx.paste.side_effect = ["old text", "selected text"]
    ctx.config_service.get_setting.side_effect = _make_get_setting(
        {
            "clipboard_poll_timeout_ms": 200,
        }
    )
    ctx.config_service.get_settings.side_effect = RuntimeError("settings read failed")

    ctx.service.run()

    ctx.translation_service.detect_language_sync.assert_not_called()
    ctx.translation_service.translate_text.assert_not_called()
    assert ctx.emitted == []
    ctx.notification_service.info.assert_not_called()
    ctx.notification_service.warning.assert_not_called()
    ctx.notification_service.error.assert_called_once_with(
        "Copy-translate error: settings read failed",
        "WhisperBridge",
    )


def test_run_warns_when_clipboard_content_does_not_change(qapp, mocker):
    ctx = _build_service(qapp, mocker)
    ctx.paste.side_effect = ["same text", "same text"]
    ctx.config_service.get_setting.side_effect = _make_get_setting(
        {
            "clipboard_poll_timeout_ms": 0,
        }
    )

    ctx.service.run()

    assert ctx.emitted == []
    ctx.translation_service.detect_language_sync.assert_not_called()
    ctx.translation_service.translate_text.assert_not_called()
    assert ctx.hotkey_service.set_paused.call_args_list == [call(True), call(False)]
    ctx.notification_service.warning.assert_called_once_with(
        "Copy-translate failed: no clipboard text detected",
        "WhisperBridge",
    )
    ctx.notification_service.info.assert_not_called()
    ctx.notification_service.error.assert_not_called()


def test_run_ignores_press_while_previous_cycle_is_running(qapp, mocker):
    """A second press during an in-progress cycle must be a full no-op."""
    ctx = _build_service(qapp, mocker)
    ctx.service._running = True

    ctx.service.run()

    assert ctx.emitted == []
    ctx.paste.assert_not_called()
    ctx.controller.press.assert_not_called()
    ctx.hotkey_service.set_paused.assert_not_called()
    assert ctx.service._running is True


def test_run_resets_running_flag_after_unexpected_error(qapp, mocker):
    """The re-entry guard must not get stuck after an error inside the cycle."""
    ctx = _build_service(qapp, mocker)
    ctx.paste.side_effect = ["old text", "selected text"]
    ctx.config_service.get_setting.side_effect = _make_get_setting(
        {
            "clipboard_poll_timeout_ms": 200,
        }
    )
    ctx.config_service.get_settings.side_effect = RuntimeError("settings read failed")

    ctx.service.run()

    assert ctx.service._running is False
    assert ctx.emitted == []
    ctx.notification_service.error.assert_called_once()


def test_empty_translation_disables_auto_copy_to_protect_clipboard(qapp, mocker):
    """Empty translated text must not be emitted with auto_copy=True: copy_text("") clears the clipboard."""
    ctx = _build_service(qapp, mocker)
    ctx.translation_service.is_available = True
    ctx.paste.side_effect = ["old text", "selected text"]
    ctx.config_service.get_setting.side_effect = _make_get_setting(
        {
            "clipboard_poll_timeout_ms": 200,
            "auto_copy_translated": True,
        }
    )
    ctx.translation_service.translate_text.return_value = TranslationResponse(
        success=True,
        translated_text="",
    )

    ctx.service.run()

    assert ctx.emitted == [("selected text", "", False, None)]
    assert ctx.service._running is False
