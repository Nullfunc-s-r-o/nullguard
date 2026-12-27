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
import importlib.util
import os
import subprocess
import sys
from typing import Any, Dict

import yaml

from nullguard.paths import DEFAULT_CONFIG_PATH
from nullguard.rules import PRESETS, compile_ignore


def load_config(config_path: str = DEFAULT_CONFIG_PATH) -> Dict[str, Any]:
    """Load and return config.yaml. Does NOT run the wizard — that lives in cli.py."""
    if not os.path.exists(config_path):
        print(f"[NullGuard] config not found at {config_path}. Run `nullguard config` to set it up.")
        sys.exit(1)
    with open(config_path) as f:
        return yaml.safe_load(f) or {}


# The daemon compiles `regex` with C++ std::regex, so Python's `re` cannot check it.
# A child process keeps the watcher's console output out of the terminal.
_CHECK_REGEX_SCRIPT = """
import os, sys, nullguard_core
try:
    nullguard_core.LogWatcher(os.devnull, sys.argv[1], 0)
except RuntimeError as exc:
    sys.stderr.write(str(exc))
    sys.exit(3)
"""


def _check_regex(path: str, pattern: object) -> None:
    error = f"Invalid regex {pattern!r} for log {path}"
    if not isinstance(pattern, str):
        raise ValueError(f"{error}: it is not text. Put the pattern in single quotes")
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
            "(it uses C++ ECMAScript syntax; only a leading (?i) flag is supported)"
        )


def check_log_config(config: Any) -> None:
    """Raise ValueError, with an actionable message, for a `logs` section the daemon cannot use."""
    if not isinstance(config, dict):
        raise ValueError("the file must contain `key: value` settings")
    for log_cfg in config.get("logs") or []:
        if not isinstance(log_cfg, dict):
            raise ValueError(f"each `logs` entry needs a `path:` key, got {log_cfg!r}")
        path = log_cfg.get("path")
        if not path:
            continue  # the daemon skips these too
        preset = log_cfg.get("preset")
        if preset is not None and preset not in PRESETS:
            raise ValueError(
                f"Unknown preset {preset!r} for log {path}: use one of {', '.join(PRESETS)}"
            )
        compile_ignore(log_cfg)
        if "regex" in log_cfg:
            _check_regex(path, log_cfg["regex"])
