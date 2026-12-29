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
nullguard/alerts.py — Sending messages to the alert channels.
"""
import json
import logging
import sqlite3
import threading
import time
from typing import Any, Dict, Optional

import apprise

from nullguard.database import get_state, set_state
from nullguard.redact import redact


class _Warnings(logging.Handler):
    """Collects the warnings that Apprise logs, the only place where it gives a reason."""

    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


# Apprise logs from its own threads, so only one message is sent at a time.
# Otherwise a failure could be reported with the reason of another one.
_send_lock = threading.Lock()


class Notifier:
    """Sends messages to all configured channels and records whether they arrived."""

    def __init__(self, urls: list[str], conn: Optional[sqlite3.Connection] = None):
        self._urls = urls
        self._conn = conn

    @classmethod
    def from_config(cls, config: Dict[str, Any],
                    conn: Optional[sqlite3.Connection] = None) -> Optional["Notifier"]:
        """Return None if alerting is off or has no URLs."""
        alerting = config.get("alerting") or {}
        urls = alerting.get("urls") or []
        return cls(urls, conn) if alerting.get("enabled") and urls else None

    def send(self, title: str, body: str) -> Optional[str]:
        """Send a Markdown message. Return None, or why a channel did not get it."""
        # Each channel separately, so that a failure can be tied to it.
        errors = [error for i, url in enumerate(self._urls, 1)
                  if (error := _send_to(i, url, title, body))]
        error = "; ".join(errors) or None
        if self._conn:
            result = json.dumps({"time": time.time(), "error": error})
            try:
                set_state(self._conn, "last_alert", result)
            except sqlite3.Error:
                pass
        return error


def _send_to(number: int, url: str, title: str, body: str) -> Optional[str]:
    channel = apprise.Apprise()
    warnings = _Warnings()
    logger = logging.getLogger("apprise")
    with _send_lock:
        logger.addHandler(warnings)
        try:
            if not channel.add(url):
                return f"alerting URL {number} is not valid"
            if channel.notify(title=title, body=body, body_format=apprise.NotifyFormat.MARKDOWN):
                return None
            reason = " ".join(warnings.messages) or "the service did not accept the message"
        except Exception as exc:
            reason = str(exc)
        finally:
            logger.removeHandler(warnings)
    return f"{channel[0].service_name}: {redact(reason)}"


def last_alert(conn: sqlite3.Connection) -> Optional[tuple[float, Optional[str]]]:
    """Return when the last message was sent and its error, if any."""
    value = get_state(conn, "last_alert")
    if value is None:
        return None
    result = json.loads(value)
    return result["time"], result["error"]
