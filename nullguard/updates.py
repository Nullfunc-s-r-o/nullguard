# Copyright (C) 2026 Nullfunc s.r.o.
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

"""
nullguard/updates.py — Finding and installing new NullGuard releases.
"""
import http.client
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from typing import Any, Optional

from nullguard import __version__
from nullguard.alerts import Notifier
from nullguard.database import get_state, set_state
from nullguard.paths import NULLGUARD_DIR

REPOSITORY = "Nullfunc-s-r-o/nullguard"
REPOSITORY_URL = f"https://github.com/{REPOSITORY}"
_TAGS_URL = f"https://api.github.com/repos/{REPOSITORY}/tags?per_page=100"

# Where install.sh puts NullGuard. Other copies (Docker, a checkout) are not updated here.
_INSTALLED_VENV = os.path.join(NULLGUARD_DIR, "venv")


class UpdateError(Exception):
    """An update could not be looked up or installed. The message is for the user."""


def _parse(version: str) -> Optional[tuple[int, ...]]:
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version)
    return tuple(map(int, match.groups())) if match else None


def is_newer(version: str, than: str = __version__) -> bool:
    new, old = _parse(version), _parse(than)
    return new is not None and old is not None and new > old


def fetch_latest_version() -> str:
    """Return the highest vX.Y.Z tag on GitHub, without the `v`."""
    request = urllib.request.Request(_TAGS_URL, headers={"User-Agent": "nullguard"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            names = [tag["name"] for tag in json.load(response)]
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError) as exc:
        raise UpdateError(f"Could not read the versions from GitHub: {exc}") from exc
    versions = [v for v in map(_parse, names) if v]
    if not versions:
        raise UpdateError("No released version was found on GitHub.")
    return ".".join(map(str, max(versions)))


# ── Installing ──────────────────────────────────────────────────────────────
def can_self_update() -> bool:
    return os.path.realpath(sys.prefix) == os.path.realpath(_INSTALLED_VENV)


def install(version: str) -> None:
    """Download the release and run its install.sh, which builds before it replaces anything."""
    with tempfile.TemporaryDirectory(prefix="nullguard-update-") as directory:
        _run([
            "git", "-c", "advice.detachedHead=false", "clone", "--quiet", "--depth", "1",
            "--branch", f"v{version}", REPOSITORY_URL, directory,
        ], "The download failed")
        # CI=1 keeps the installer from asking questions.
        _run(["bash", os.path.join(directory, "install.sh")], "The installation failed",
             env={**os.environ, "CI": "1"})


def _run(command: list[str], error: str, **options: Any) -> None:
    try:
        subprocess.run(command, check=True, **options)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise UpdateError(f"{error}: {exc}") from exc


# ── Daily check in the daemon ───────────────────────────────────────────────
def known_update(conn: sqlite3.Connection) -> Optional[str]:
    """Return the newer version that the daemon has found, if any."""
    latest = get_state(conn, "latest_version")
    return latest if latest and is_newer(latest) else None


class UpdateChecker:
    """Looks for a new release once a day and announces each one once. Installs nothing."""

    INTERVAL = 24 * 3600

    def __init__(self, conn: sqlite3.Connection, notifier: Optional[Notifier]):
        self._conn = conn
        self._notifier = notifier
        # Kept in the database, so that a restart does not check again.
        self._last_check = float(get_state(conn, "update_checked_at") or 0)

    def poll(self) -> None:
        """Called from the main loop. The check itself runs in a thread."""
        now = time.time()
        if now - self._last_check < self.INTERVAL:
            return
        self._last_check = now
        threading.Thread(target=self.check, daemon=True).start()

    def check(self) -> None:
        try:
            latest = fetch_latest_version()
        except UpdateError:
            return
        set_state(self._conn, "update_checked_at", str(time.time()))
        set_state(self._conn, "latest_version", latest)
        if not self._notifier or not is_newer(latest):
            return
        if get_state(self._conn, "announced_version") != latest and self._announce(latest):
            set_state(self._conn, "announced_version", latest)

    def _announce(self, latest: str) -> bool:
        host = socket.gethostname()
        action = "Run `nullguard update` to install it." if can_self_update() \
            else "Rebuild the Docker image or your own installation to get it."
        error = self._notifier.send(
            title=f"⬆️ [{host}] NullGuard {latest} is available",
            body=(
                f"- **Host:** {host}\n"
                f"- **Installed Version:** {__version__}\n"
                f"- **New Version:** {latest}\n\n"
                f"{action}\n\n"
                f"{REPOSITORY_URL}/blob/v{latest}/CHANGELOG.md"
            ),
        )
        return error is None
