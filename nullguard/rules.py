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


def user_patterns(log_cfg: Dict[str, Any], key: str) -> list[str]:
    """Return the `regex` or `ignore` patterns of one `logs` entry: one string or a list."""
    value = log_cfg.get(key)
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _uses_builtin_rules(log_cfg: Dict[str, Any]) -> bool:
    return log_cfg.get("preset") == "default" or not user_patterns(log_cfg, "regex")


def log_patterns(log_cfg: Dict[str, Any]) -> list[str]:
    """
    Return the patterns that raise an incident for one `logs` entry.
    With a preset, `regex` adds to the built-in rules; without one, it replaces them.
    """
    builtin = [DEFAULT_SMART_REGEX] if _uses_builtin_rules(log_cfg) else []
    return builtin + user_patterns(log_cfg, "regex")


def compile_ignore(log_cfg: Dict[str, Any]) -> list[re.Pattern[str]]:
    """
    Compile the ignore patterns for one `logs` entry. The user's patterns are added
    to the built-in ones, which apply only together with the built-in rules.
    """
    builtin = list(DEFAULT_IGNORE_PATTERNS) if _uses_builtin_rules(log_cfg) else []
    return [re.compile(p) for p in builtin + user_patterns(log_cfg, "ignore")]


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
