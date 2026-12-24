from threading import Event, Thread
from types import SimpleNamespace

import pytest

import whisperbridge.services.hotkey_service as hotkey_module
from whisperbridge.services.config_service import config_service
from whisperbridge.services.hotkey_service import HotkeyService
from whisperbridge.utils.keyboard_utils import KeyboardUtils


@pytest.fixture
def hotkey_service(monkeypatch):
    monkeypatch.setattr(hotkey_module, "PYNPUT_AVAILABLE", True)
    service = HotkeyService()
    yield service
    service.stop()


def test_register_hotkey_normalizes_and_rejects_duplicates(hotkey_service, mocker, monkeypatch):
    monkeypatch.setattr(KeyboardUtils, "get_platform", lambda: "windows")
    callback = mocker.Mock()

    assert hotkey_service.register_hotkey("CTRL + SHIFT + A", callback)
    assert list(hotkey_service._hotkeys) == ["ctrl+shift+a"]
    assert not hotkey_service.register_hotkey("shift+ctrl+a", callback)
    assert not hotkey_service.register_hotkey("ctrl+unknown", callback)


def test_register_application_hotkeys_stores_callbacks_directly(hotkey_service, mocker):
    settings = SimpleNamespace(
        translate_hotkey="ctrl+shift+t",
        quick_translate_hotkey="ctrl+shift+q",
        copy_translate_hotkey="ctrl+shift+c",
    )
    config_service = mocker.Mock()
    config_service.get_settings.return_value = settings

    callbacks = [mocker.Mock() for _ in range(3)]
    hotkey_service.register_application_hotkeys(config_service, *callbacks)

    assert hotkey_service._hotkeys == {
        "ctrl+shift+t": callbacks[0],
        "ctrl+shift+q": callbacks[1],
        "ctrl+shift+c": callbacks[2],
    }


def test_repeated_application_hotkey_keeps_the_first_and_the_service_starts(hotkey_service, mocker, monkeypatch):
    """Translate and quick translate share a combination: the first one is registered, the repeat is refused."""
    monkeypatch.setattr(KeyboardUtils, "get_platform", lambda: "windows")
    vk_map = {"ctrl+shift+t": {16, 17, 84}, "ctrl+shift+c": {16, 17, 67}}
    monkeypatch.setattr(KeyboardUtils, "get_vks_for_hotkey", vk_map.__getitem__)
    mocker.patch.object(hotkey_module.keyboard, "Listener")
    queued = []
    mocker.patch.object(hotkey_service._executor, "start", side_effect=queued.append)
    settings = SimpleNamespace(
        translate_hotkey="ctrl+shift+t",
        quick_translate_hotkey="ctrl+shift+t",
        copy_translate_hotkey="ctrl+shift+c",
    )
    config_service = mocker.Mock()
    config_service.get_settings.return_value = settings
    on_translate, on_quick_translate, on_copy_translate = (mocker.Mock() for _ in range(3))

    hotkey_service.register_application_hotkeys(config_service, on_translate, on_quick_translate, on_copy_translate)

    assert hotkey_service._hotkeys == {"ctrl+shift+t": on_translate, "ctrl+shift+c": on_copy_translate}
    assert hotkey_service.start()
    for vk in (17, 16, 84):
        hotkey_service._on_press_raw(SimpleNamespace(vk=vk))
    for runnable in queued:
        runnable.run()
    on_translate.assert_called_once_with()
    on_quick_translate.assert_not_called()


def test_hotkey_triggers_once_until_release(hotkey_service, mocker, monkeypatch):
    monkeypatch.setattr(KeyboardUtils, "get_platform", lambda: "windows")
    monkeypatch.setattr(KeyboardUtils, "get_vks_for_hotkey", lambda _: {16, 17, 65})
    callback = mocker.Mock()
    hotkey_service.register_hotkey("ctrl+shift+a", callback)
    hotkey_service._register_all_hotkeys()
    mocker.patch.object(hotkey_service._executor, "start", side_effect=lambda runnable: runnable.run())

    ctrl = SimpleNamespace(vk=17)
    shift = SimpleNamespace(vk=16)
    key_a = SimpleNamespace(vk=65)
    hotkey_service._on_press_raw(ctrl)
    hotkey_service._on_press_raw(shift)
    hotkey_service._on_press_raw(key_a)
    hotkey_service._on_press_raw(key_a)
    callback.assert_called_once_with()

    hotkey_service._on_release_raw(key_a)
    hotkey_service._on_press_raw(key_a)
    assert callback.call_count == 2


def test_multiple_hotkeys_keep_their_callbacks(hotkey_service, mocker, monkeypatch):
    monkeypatch.setattr(KeyboardUtils, "get_platform", lambda: "windows")
    vk_map = {
        "ctrl+shift+a": {16, 17, 65},
        "ctrl+shift+b": {16, 17, 66},
    }
    monkeypatch.setattr(KeyboardUtils, "get_vks_for_hotkey", vk_map.__getitem__)
    callbacks = [mocker.Mock(), mocker.Mock()]
    hotkey_service.register_hotkey("ctrl+shift+a", callbacks[0])
    hotkey_service.register_hotkey("ctrl+shift+b", callbacks[1])
    hotkey_service._register_all_hotkeys()
    queued = []
    mocker.patch.object(hotkey_service._executor, "start", side_effect=queued.append)

    for vk in (17, 16, 65, 66):
        hotkey_service._on_press_raw(SimpleNamespace(vk=vk))

    for runnable in queued:
        runnable.run()

    callbacks[0].assert_called_once_with()
    callbacks[1].assert_called_once_with()


def test_hotkey_callback_does_not_hold_service_lock(hotkey_service):
    callback_started = Event()
    allow_callback_to_finish = Event()

    def callback():
        callback_started.set()
        allow_callback_to_finish.wait(timeout=2)

    callback_thread = Thread(
        target=hotkey_service._run_hotkey_callback,
        args=(callback, "ctrl+shift+a", hotkey_service._generation),
    )
    callback_thread.start()
    assert callback_started.wait(timeout=1)

    pause_thread = Thread(target=lambda: hotkey_service.set_paused(True))
    pause_thread.start()
    try:
        pause_thread.join(timeout=0.2)
        assert not pause_thread.is_alive()
    finally:
        allow_callback_to_finish.set()
        callback_thread.join(timeout=1)
        pause_thread.join(timeout=1)


@pytest.mark.parametrize("end", [
    lambda service: service.clear_hotkeys(),
    lambda service: service.set_paused(True),
    lambda service: service.stop(),
], ids=["clear", "pause", "stop"])
def test_press_on_its_way_is_dropped(hotkey_service, mocker, monkeypatch, end):
    monkeypatch.setattr(KeyboardUtils, "get_platform", lambda: "windows")
    monkeypatch.setattr(KeyboardUtils, "get_vks_for_hotkey", lambda _: {16, 17, 65})
    callback = mocker.Mock()
    queued = []
    hotkey_service.register_hotkey("ctrl+shift+a", callback)
    hotkey_service._register_all_hotkeys()
    mocker.patch.object(hotkey_service._executor, "start", side_effect=queued.append)
    for vk in (17, 16, 65):
        hotkey_service._on_press_raw(SimpleNamespace(vk=vk))

    end(hotkey_service)

    queued[0].run()
    callback.assert_not_called()


def test_start_without_resolvable_hotkeys_does_not_listen(hotkey_service, mocker, monkeypatch):
    monkeypatch.setattr(KeyboardUtils, "get_platform", lambda: "windows")
    monkeypatch.setattr(KeyboardUtils, "get_vks_for_hotkey", lambda _: set())
    listener = mocker.patch.object(hotkey_module.keyboard, "Listener")
    assert hotkey_service.register_hotkey("ctrl+shift+a", mocker.Mock())

    assert not hotkey_service.start()
    listener.assert_not_called()


def test_start_listener_failure_cleans_up(hotkey_service, mocker, monkeypatch):
    monkeypatch.setattr(KeyboardUtils, "get_platform", lambda: "windows")
    monkeypatch.setattr(KeyboardUtils, "get_vks_for_hotkey", lambda _: {16, 17, 65})
    hotkey_service.register_hotkey("ctrl+shift+a", mocker.Mock())
    new_listener = mocker.Mock()
    new_listener.start.side_effect = RuntimeError("listener failed")
    mocker.patch.object(hotkey_module.keyboard, "Listener", return_value=new_listener)

    assert not hotkey_service.start()
    assert hotkey_service._listener is None
    new_listener.stop.assert_called_once_with()

    new_listener.start.side_effect = None
    assert hotkey_service.start()


def test_hotkey_set_after_a_start_without_hotkeys_works_without_a_restart(ui, mocker):
    """With no valid hotkeys at startup the service used to be dropped until the next launch."""
    from whisperbridge.services import app_services

    mocker.patch.object(app_services, "UIService", return_value=ui)
    mocker.patch.object(app_services, "init_api_manager")
    listeners = []

    def new_listener(**_):
        listeners.append(mocker.Mock())
        return listeners[-1]

    mocker.patch.object(hotkey_module.keyboard, "Listener", side_effect=new_listener)
    names = ("translate_hotkey", "quick_translate_hotkey", "copy_translate_hotkey")
    config_service.update_settings(dict.fromkeys(names, ""))
    services = app_services.AppServices(app=mocker.Mock())
    on_quick_translate = mocker.Mock()
    services.setup_services(mocker.Mock(), on_quick_translate, mocker.Mock())
    assert listeners == []

    config_service.set_setting("quick_translate_hotkey", "ctrl+shift+q")
    services.reload_hotkeys()

    assert [listener.stop.called for listener in listeners] == [False]
    assert services.hotkey_service._hotkeys == {"ctrl+shift+q": on_quick_translate}

    config_service.set_setting("quick_translate_hotkey", "ctrl+shift+w")
    services.reload_hotkeys()
    assert [listener.stop.called for listener in listeners] == [True, False]
    assert services.hotkey_service._hotkeys == {"ctrl+shift+w": on_quick_translate}

    services.stop_hotkeys()
    assert [listener.stop.called for listener in listeners] == [True, True]
