"""Self-update of the packaged exe from GitHub Releases."""

import hashlib
import os
import re
import subprocess
import sys
from typing import Callable, NamedTuple, Optional

import httpx
from loguru import logger

from .version import __version__

RELEASES_PAGE = "https://github.com/catgirl3d/WhisperBridge/releases/latest"
LATEST_RELEASE_API = "https://api.github.com/repos/catgirl3d/WhisperBridge/releases/latest"
ASSET_NAME = "WhisperBridge.exe"
RESTART_EXIT_CODE = 1000


class Update(NamedTuple):
    version: str
    url: str
    digest: str  # "sha256:<hex>", as reported by GitHub


def _version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", text)[:3])


def find_update() -> Optional[Update]:
    """Return the latest release if it is newer than this app and its exe is uploaded."""
    response = httpx.get(LATEST_RELEASE_API, timeout=10)
    response.raise_for_status()
    release = response.json()

    latest = _version_tuple(release["tag_name"])
    if latest <= _version_tuple(__version__):
        return None

    for asset in release["assets"]:
        if asset["name"] == ASSET_NAME:
            return Update(".".join(map(str, latest)), asset["browser_download_url"], asset["digest"])
    return None


def download(update: Update, cancelled: Callable[[], bool]) -> None:
    """Download the new exe next to the running one as `<exe>.new` and verify its checksum."""
    sha = hashlib.sha256()
    with open(sys.executable + ".new", "wb") as f, httpx.stream("GET", update.url, follow_redirects=True, timeout=10) as response:
        response.raise_for_status()
        for chunk in response.iter_bytes():
            if cancelled():
                raise InterruptedError("Download cancelled")
            f.write(chunk)
            sha.update(chunk)

    if update.digest != f"sha256:{sha.hexdigest()}":
        raise ValueError("Checksum of the downloaded file does not match")


def swap_and_restart() -> None:
    """Replace the running exe with the downloaded one and start it.

    Must be the last thing the process does: the exe holds our bundled modules,
    so any import after the swap would read from the wrong file.
    """
    exe = sys.executable
    try:
        os.replace(exe, exe + ".old")  # Windows allows renaming a running exe, but not overwriting it
        try:
            os.replace(exe + ".new", exe)
        except OSError:
            os.replace(exe + ".old", exe)
            raise
    except OSError as e:
        logger.error(f"Update was not installed, restarting the current version: {e}")

    # Without the reset, PyInstaller makes the new process reuse the old version's unpacked files.
    subprocess.Popen([exe], env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})


def remove_leftovers() -> None:
    """Delete files left by a previous update or an interrupted download."""
    for suffix in (".old", ".new"):
        try:
            os.remove(sys.executable + suffix)
        except OSError:
            pass  # Nothing to delete, or the old process is still exiting: the next start will retry
