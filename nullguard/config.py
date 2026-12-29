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
nullguard/config.py — Loading and checking config.yaml.
"""
import difflib
import importlib.util
import os
import re
import subprocess
import sys
import warnings
from typing import Any, Callable, Dict, Iterable

import yaml

from nullguard.health import SystemHealthMonitor
from nullguard.paths import DEFAULT_CONFIG_PATH
from nullguard.rules import PRESETS, user_patterns


def load_config(config_path: str = DEFAULT_CONFIG_PATH) -> Dict[str, Any]:
    """Load and return config.yaml. Does NOT run the wizard — that lives in cli.py."""
    if not os.path.exists(config_path):
        print(f"[NullGuard] config not found at {config_path}. Run `nullguard config` to set it up.")
        sys.exit(1)
    with open(config_path) as f:
        return _drop_empty(yaml.safe_load(f)) or {}


def _drop_empty(value: Any) -> Any:
    """Remove keys without a value, so that an empty `alerting:` means its defaults."""
    if isinstance(value, dict):
        return {k: _drop_empty(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_drop_empty(v) for v in value]
    return value


# ── Value checks ────────────────────────────────────────────────────────────
# Each takes the setting's name and value, and raises ValueError if the daemon cannot use it.
def _flag(name: str, value: Any) -> None:
    if not isinstance(value, bool):
        raise ValueError(f"`{name}` must be true or false, got {value!r}")


def _text(name: str, value: Any) -> None:
    if not isinstance(value, str) or not value:
        raise ValueError(f"`{name}` must be text, got {value!r}")


def _number(name: str, value: Any) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not value >= 0:
        is_comma = isinstance(value, str) and re.fullmatch(r"\d+,\d+", value)
        hint = f"; write it with a dot: {value.replace(',', '.')}" if is_comma else ""
        raise ValueError(f"`{name}` must be a number, 0 or more, got {value!r}{hint}")


def _threshold(name: str, value: Any) -> None:
    _number(name, value)
    if value == 0:
        raise ValueError(
            f"`{name}` must be above 0, because 0 alerts all the time; "
            "remove the line to turn this alert off"
        )


def _text_list(name: str, value: Any) -> None:
    if not isinstance(value, list):
        raise ValueError(f"`{name}` must be a list, got {value!r}")
    for item in value:
        _text(name, item)


def _section(keys: Dict[str, Callable[[str, Any], None]]) -> Callable[[str, Any], None]:
    def check(name: str, value: Any) -> None:
        if not isinstance(value, dict):
            raise ValueError(f"`{name}` must contain `key: value` settings, got {value!r}")
        _check_keys(name, value, keys)
        for key, item in value.items():
            keys[key](f"{name}.{key}", item)
    return check


def _check_keys(name: str, value: Dict[Any, Any], known: Iterable[str]) -> None:
    for key in value:
        if key not in known:
            close = difflib.get_close_matches(str(key), known, n=1)
            hint = f"did you mean `{close[0]}`?" if close else f"known: {', '.join(known)}"
            raise ValueError(f"unknown setting `{key}` in {name}; {hint}")


# ── Log patterns ────────────────────────────────────────────────────────────
# A child process keeps the watcher's console output out of the terminal.
_CHECK_REGEX_SCRIPT = """
import os, sys, nullguard_core
try:
    nullguard_core.LogWatcher(os.devnull, [sys.argv[1]], 0)
except RuntimeError as exc:
    sys.stderr.write(str(exc))
    sys.exit(3)
"""


def _check_pattern(path: str, key: str, pattern: object) -> None:
    """
    `regex` is matched by C++ std::regex and `ignore` by Python's `re`. Both settings
    accept only what both engines compile, so that users have one syntax to know.
    """
    error = f"Invalid {key} {pattern!r} for log {path}"
    if not isinstance(pattern, str):
        raise ValueError(f"{error}: expected a string or a list of strings, in single quotes")
    if not pattern:
        raise ValueError(f"{error}: it matches an empty line, so it would match every line")
    try:
        with warnings.catch_warnings():
            # Python only warns about syntax it reads differently, such as [[:alpha:]].
            warnings.simplefilter("error", FutureWarning)
            compiled = re.compile(pattern)
    except (re.error, FutureWarning) as exc:
        raise ValueError(f"{error}: {exc}") from exc
    if key == "ignore" and compiled.search(""):
        raise ValueError(f"{error}: it matches an empty line, so it would hide every line")
    _check_cpp_pattern(error, pattern)


def _check_cpp_pattern(error: str, pattern: str) -> None:
    spec = importlib.util.find_spec("nullguard_core")
    if spec is None or spec.origin is None:
        return  # the C++ core is not built; the daemon reports that itself
    search_path = [os.path.dirname(spec.origin), os.environ.get("PYTHONPATH", "")]
    try:
        # -P keeps the current directory off the import path, so a file there is never run.
        result = subprocess.run(
            [sys.executable, "-P", "-c", _CHECK_REGEX_SCRIPT, pattern],
            capture_output=True, text=True, timeout=10,
            env={**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, search_path))},
        )
    except subprocess.TimeoutExpired:
        return
    if result.returncode == 3:
        raise ValueError(
            f"{error}: {result.stderr.strip()} "
            "(lookbehind, named groups and flags other than a leading (?i) are not supported)"
        )


def _logs(name: str, value: Any) -> None:
    if not isinstance(value, list):
        raise ValueError(f"`{name}` must be a list of entries that start with `- path:`")
    for log_cfg in value:
        if not isinstance(log_cfg, dict) or not log_cfg.get("path"):
            raise ValueError(f"each `logs` entry needs a `path:` key, got {log_cfg!r}")
        path = log_cfg["path"]
        _text("logs.path", path)
        _check_keys(f"log {path}", log_cfg, ("path", "preset", "regex", "ignore"))
        preset = log_cfg.get("preset")
        if preset is not None and preset not in PRESETS:
            raise ValueError(
                f"Unknown preset {preset!r} for log {path}: use one of {', '.join(PRESETS)}"
            )
        for key in ("regex", "ignore"):
            for pattern in user_patterns(log_cfg, key):
                _check_pattern(path, key, pattern)


# ── Schema ──────────────────────────────────────────────────────────────────
# Every setting the daemon reads. A new one must be added here.
_SCHEMA: Dict[str, Callable[[str, Any], None]] = {
    "ai_analysis": _section({
        "enabled": _flag,
        "model": _text,
        "throttle_interval_seconds": _number,
        "throttle_burst": _number,
    }),
    "alerting": _section({"enabled": _flag, "urls": _text_list}),
    "logs": _logs,
    "log_alerts": _section({"cooldown_seconds": _number}),
    "updates": _section({"check": _flag}),
    "health_alerts": _section({
        "cooldown_seconds": _number,
        "sustained_cycles": _number,
        "sustained_seconds": _number,
        "min_load_5m": _number,
        "notify_recovery": _flag,
        "recovery_seconds": _number,
        "thresholds": _section(dict.fromkeys(SystemHealthMonitor.CHECKS, _threshold)),
    }),
}


def check_config(config: Any) -> None:
    """Raise ValueError, with an actionable message, for a config the daemon cannot use."""
    if not isinstance(config, dict):
        raise ValueError("the file must contain `key: value` settings")
    _check_keys("the config", config, _SCHEMA)
    for key, value in config.items():
        _SCHEMA[key](key, value)
