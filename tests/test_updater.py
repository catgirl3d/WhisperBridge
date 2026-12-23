"""Tests for the GitHub Releases self-updater."""

import hashlib
import sys
from contextlib import contextmanager

import httpx
import pytest

from whisperbridge.core import updater
from whisperbridge.core.updater import Update

NEW_EXE = b"new exe bytes"
UPDATE = Update("1.3.0", "https://example.test/WhisperBridge.exe", f"sha256:{hashlib.sha256(NEW_EXE).hexdigest()}")


def _mock_release(mocker, tag, assets):
    response = httpx.Response(200, json={"tag_name": tag, "assets": assets}, request=httpx.Request("GET", "https://example.test"))
    mocker.patch.object(updater.httpx, "get", return_value=response)


EXE_ASSET = {"name": "WhisperBridge.exe", "browser_download_url": UPDATE.url, "digest": UPDATE.digest}


@pytest.fixture
def exe(tmp_path, mocker):
    """A fake installed exe that the updater believes it is running from."""
    path = tmp_path / "WhisperBridge.exe"
    path.write_bytes(b"old exe bytes")
    mocker.patch.object(sys, "executable", str(path))
    return path


@pytest.fixture
def served_exe(mocker):
    @contextmanager
    def stream(method, url, **kwargs):
        yield httpx.Response(200, content=NEW_EXE, request=httpx.Request(method, url))

    mocker.patch.object(updater.httpx, "stream", stream)


@pytest.mark.parametrize(
    "current, tag, is_newer",
    [
        ("1.2.7", "WhisperBridge-v1.3.0", True),
        ("1.9.0", "v1.10.0", True),  # numeric, not alphabetical
        ("1.2.7", "WhisperBridge-v1.2.7", False),
        ("1.3.0", "WhisperBridge-v1.2.9", False),
    ],
)
def test_find_update_compares_versions(mocker, current, tag, is_newer):
    mocker.patch.object(updater, "__version__", current)
    _mock_release(mocker, tag, [EXE_ASSET])

    update = updater.find_update()

    assert (update is not None) == is_newer
    if update:
        assert update == (tag.rpartition("v")[2], UPDATE.url, UPDATE.digest)


def test_find_update_ignores_release_whose_exe_is_not_uploaded_yet(mocker):
    mocker.patch.object(updater, "__version__", "1.2.7")
    _mock_release(mocker, "WhisperBridge-v1.3.0", [])

    assert updater.find_update() is None


def test_download_and_swap_replace_exe_and_start_it_with_clean_environment(mocker, exe, served_exe):
    popen = mocker.patch.object(updater.subprocess, "Popen")

    updater.download(UPDATE, cancelled=lambda: False)
    assert exe.read_bytes() == b"old exe bytes"  # the running exe is untouched until the swap
    updater.swap_and_restart()

    assert exe.read_bytes() == NEW_EXE
    assert popen.call_args.args == ([str(exe)],)
    assert popen.call_args.kwargs["env"]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"

    updater.remove_leftovers()
    assert [p.name for p in exe.parent.iterdir()] == ["WhisperBridge.exe"]


def test_download_rejects_wrong_checksum(exe, served_exe):
    with pytest.raises(ValueError, match="Checksum"):
        updater.download(UPDATE._replace(digest="sha256:0"), cancelled=lambda: False)


def test_download_stops_when_cancelled(exe, served_exe):
    with pytest.raises(InterruptedError):
        updater.download(UPDATE, cancelled=lambda: True)


def test_failed_swap_restores_and_restarts_current_version(mocker, exe):
    popen = mocker.patch.object(updater.subprocess, "Popen")

    updater.swap_and_restart()  # there is no .new file, so the second rename fails

    assert exe.read_bytes() == b"old exe bytes"
    popen.assert_called_once()
