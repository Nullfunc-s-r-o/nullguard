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
nullguard/rules.py — Which log lines raise an incident, and which of them are the same.
"""
import hashlib
import re
from typing import Any, Dict

# Reports of a process killed for lack of memory. Most contain none of the severity words.
_OOM_KILL_PHRASES = (
    r"out of memory: killed process|invoked oom-killer|killed by the oom killer"
    r"|killed \S+ due to memory pressure"
)

DEFAULT_SMART_REGEX = (
    r"(?i)\b(error|err|crit|critical|fatal|panic|exception|traceback|"
    r"fail|failed|warn|warning|alert|emerg|" + _OOM_KILL_PHRASES + r")\b"
)

# Known-harmless lines matched by DEFAULT_SMART_REGEX. Anchored on the verb and
# the end of the line, so real failures of the same unit still alert.
DEFAULT_IGNORE_PATTERNS = (
    r"(?:^|\s)systemd\[1\]: (?:Starting|Started|Finished|Stopping|Stopped) "
    r"(?:update-notifier-download\.(?:service|timer) - )?"
    r"Download data for packages that failed at package install time\.{1,3}$",
)

# Messages that always report a genuine failure. No ignore pattern can drop them.
PROTECTED_FAILURE_REGEX = re.compile(
    r"systemd\[\d+\]: (?:Failed to start |Dependency failed for |.*: Failed with result '"
    r"|.* entered failed state)"
    r"|segfault at |Kernel panic|core dumped|dumped core"
    r"|(?i:" + _OOM_KILL_PHRASES + r")"
)

PRESETS = ("default",)


def log_patterns(log_cfg: Dict[str, Any]) -> tuple[str, str]:
    """
    Return the watcher's main and extra pattern for one `logs` entry.
    With a preset, `regex` adds to the built-in rules; without one, it replaces them.
    """
    custom = log_cfg.get("regex")
    if log_cfg.get("preset") == "default":
        return DEFAULT_SMART_REGEX, custom or ""
    return (DEFAULT_SMART_REGEX if custom is None else custom), ""


def compile_ignore(log_cfg: Dict[str, Any]) -> list[re.Pattern[str]]:
    """
    Compile the ignore patterns for one `logs` entry of config.yaml.
    Built-in patterns apply only when the entry uses the default regex;
    the user's `ignore` patterns (a string or a list) are added to them.
    """
    path = log_cfg.get("path")
    user = log_cfg.get("ignore") or []
    if isinstance(user, str):
        user = [user]
    if not isinstance(user, list):
        raise ValueError(f"Invalid ignore setting for log {path}: expected a string or a list")
    uses_default = log_cfg.get("preset") == "default" or "regex" not in log_cfg
    builtin = list(DEFAULT_IGNORE_PATTERNS) if uses_default else []

    compiled: list[re.Pattern[str]] = []
    for pattern in builtin + user:
        error = f"Invalid ignore pattern {pattern!r} for log {path}"
        if not isinstance(pattern, str):
            raise ValueError(f"{error}: it is not text. Put the pattern in single quotes")
        try:
            regex = re.compile(pattern)
        except re.error as exc:
            raise ValueError(f"{error}: {exc}") from exc
        if regex.search(""):
            raise ValueError(f"{error}: it matches an empty line, so it would hide every line")
        compiled.append(regex)
    return compiled


def filter_events(events: list[str], ignore: list[re.Pattern[str]]) -> list[str]:
    """Drop the lines that match an ignore pattern and are not a protected failure."""
    return [
        e for e in events
        if PROTECTED_FAILURE_REGEX.search(e) or not any(p.search(e) for p in ignore)
    ]


# Numbers are dropped from a line before it is hashed, except those that tell failures
# apart: exit codes, and ports of a host. Ports from 32768 up are left out, because
# Linux gives them to clients and they differ on every connection.
_NUMBERS_REGEX = re.compile(
    r"(?P<keep>\b(?:status|code|errno|signal)[=:\s]+-?\d{1,3}\b"
    r"|(?:\.[\w-]+|\blocalhost|[/@][\w-]+|\]):(?:[1-9]\d{0,3}|[12]\d{4}|3[01]\d{3})\b)"
    r"|\b\d+\b", re.I
)


def get_log_hash(event: str) -> str:
    """SHA256 of a normalized log line — strips ephemeral data for deduplication."""
    s = re.sub(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?", "", event)
    s = re.sub(r"[A-Z][a-z]{2}\s+\d+\s+\d{2}:\d{2}:\d{2}", "", s)
    s = re.sub(r"0x[a-fA-F0-9]+", "", s)
    s = re.sub(r"[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{12}", "", s)
    s = re.sub(r"\b\d{1,2}:\d{2}:\d{2}\b", "", s)
    s = _NUMBERS_REGEX.sub(lambda m: m["keep"] or "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return hashlib.sha256(s.encode()).hexdigest()
