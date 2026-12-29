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
nullguard/health.py — OS metric formatting and threshold alerts.
"""
import json
import socket
import sqlite3
import threading
import time
from dataclasses import dataclass
from typing import Dict, Optional

from nullguard.alerts import Notifier
from nullguard.database import get_state, set_state


def build_metrics_str(metrics: Dict[str, float], docker_run: int, docker_total: int) -> str:
    docker_str = f"{docker_run}/{docker_total}" if docker_total >= 0 else "N/A"
    return (
        f"CPU: {metrics.get('cpu_usage_percent',0):.1f}% | "
        f"RAM: {metrics.get('ram_usage_percent',0):.1f}% | "
        f"Containers: {docker_str} | "
        f"Zombies: {int(metrics.get('zombie_processes',0))} | "
        f"Tasks: {int(metrics.get('total_processes',0))}\n"
        f"DISK: {metrics.get('disk_used_percent',0):.1f}% of "
        f"{metrics.get('disk_total_gb',0):.1f}GB | "
        f"LOAD: {metrics.get('load_1m',0):.2f}, "
        f"{metrics.get('load_5m',0):.2f}, "
        f"{metrics.get('load_15m',0):.2f} | "
        f"SWAP: {metrics.get('swap_used_percent',0):.1f}%"
    )


def format_duration(seconds: float) -> str:
    """Format a duration for people: '45s', '12 min', '2 h 5 min'."""
    if seconds < 60:
        return f"{int(seconds)}s"
    minutes = int(seconds // 60)
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60} min"


@dataclass
class _MetricState:
    """Alert state of one metric."""

    breach_count: int = 0
    breach_start: float = 0.0
    last_alert: Optional[float] = None
    # From the first alert until the recovery
    firing: bool = False
    firing_since: float = 0.0
    peak: float = 0.0
    normal_since: Optional[float] = None


class SystemHealthMonitor:
    """Reports OS metrics that stay above their thresholds, and their return to normal."""

    CHECKS = {
        "cpu":      ("cpu_usage_percent", "CPU Usage",        "%", 1),
        "ram":      ("ram_usage_percent", "RAM Usage",        "%", 1),
        "disk":     ("disk_used_percent", "Disk Usage",       "%", 1),
        "swap":     ("swap_used_percent", "Swap Usage",       "%", 1),
        "load":     ("load_1m",           "Load Average 1m",  "",  2),
        "load_1m":  ("load_1m",           "Load Average 1m",  "",  2),
        "load_5m":  ("load_5m",           "Load Average 5m",  "",  2),
        "load_15m": ("load_15m",          "Load Average 15m", "",  2),
    }

    def __init__(
        self,
        thresholds: Dict[str, float],
        cooldown_seconds: float = 300,
        sustained_cycles: int = 3,
        sustained_seconds: float = 0.0,
        min_load_5m: Optional[float] = None,
        notify_recovery: bool = True,
        recovery_seconds: float = 60,
        conn: Optional[sqlite3.Connection] = None,
    ):
        self.thresholds = thresholds
        self.cooldown = cooldown_seconds
        self.sustained_cycles = max(1, sustained_cycles)
        self.sustained_seconds = sustained_seconds
        self.min_load_5m = min_load_5m
        self.notify_recovery = notify_recovery
        self.recovery_seconds = recovery_seconds
        self._conn = conn
        self._saved = "{}"
        self._states = self._load_states()

    def _load_states(self) -> Dict[str, _MetricState]:
        """Restore open alerts and cooldowns, so that they survive a restart."""
        if self._conn is None:
            return {}
        self._saved = get_state(self._conn, "health_alerts") or "{}"
        states = {}
        for key, saved in json.loads(self._saved).items():
            if key not in self.thresholds:
                continue
            state = _MetricState(
                firing=saved["firing"], firing_since=saved["firing_since"], peak=saved["peak"])
            # With a new threshold, a breach is news and does not wait for the old cooldown.
            if saved["threshold"] == self.thresholds[key]:
                state.last_alert = saved["last_alert"]
            states[key] = state
        return states

    def _save_states(self) -> None:
        if self._conn is None:
            return
        current = json.dumps({
            key: {
                "threshold": self.thresholds[key],
                "last_alert": state.last_alert,
                "firing": state.firing,
                "firing_since": state.firing_since,
                "peak": state.peak,
            }
            for key, state in self._states.items() if state.firing or state.last_alert is not None
        })
        if current != self._saved:
            set_state(self._conn, "health_alerts", current)
            self._saved = current

    def check(self, metrics: Dict[str, float], notifier: Optional[Notifier], metrics_str: str) -> None:
        if not notifier or not self.thresholds:
            return
        now = time.time()
        for key, threshold in self.thresholds.items():
            if key not in self.CHECKS:
                continue
            value = metrics.get(self.CHECKS[key][0], 0.0)
            state = self._states.setdefault(key, _MetricState())
            self._check_breach(key, state, value, threshold, now, metrics, notifier, metrics_str)
            self._check_recovery(key, state, value, threshold, now, notifier, metrics_str)
        self._save_states()

    def _check_breach(self, key: str, state: _MetricState, value: float, threshold: float,
                      now: float, metrics: Dict[str, float], notifier: Notifier,
                      metrics_str: str) -> None:
        is_breached = value >= threshold

        # Optional: correlate 5-minute Load Average with CPU to determine genuine system stress
        if key == "cpu" and self.min_load_5m is not None:
            is_breached = is_breached and metrics.get("load_5m", 0.0) >= self.min_load_5m

        if not is_breached:
            state.breach_count = 0
            return

        if state.breach_count == 0:
            state.breach_start = now
        state.breach_count += 1
        duration = now - state.breach_start

        # Ensure metric stays breached for sustained window before alerting
        if state.breach_count < self.sustained_cycles or duration < self.sustained_seconds:
            return
        if state.last_alert is not None and now - state.last_alert < self.cooldown:
            return

        state.last_alert = now
        if not state.firing:
            state.firing = True
            state.firing_since = state.breach_start
            state.peak = value

        sustained_desc = f"{state.breach_count} cycles"
        if duration >= 1.0:
            sustained_desc += f" (~{duration:.0f}s)"

        extra_info: Dict[str, str] = {}
        if key == "cpu":
            extra_info["5m Load Average"] = f"{metrics.get('load_5m', 0.0):.2f}"

        _, label, unit, precision = self.CHECKS[key]
        threading.Thread(
            target=self._send_alert,
            args=(
                notifier, label, value, threshold, unit, precision,
                metrics_str, None, sustained_desc, extra_info
            ),
            daemon=True,
        ).start()

    def _check_recovery(self, key: str, state: _MetricState, value: float, threshold: float,
                        now: float, notifier: Notifier, metrics_str: str) -> None:
        """Report the end of an alert once the metric has stayed below its threshold."""
        if not state.firing:
            return
        state.peak = max(state.peak, value)
        # Compares the value alone: a high CPU below min_load_5m is not a recovery.
        if value >= threshold:
            state.normal_since = None
            return
        if state.normal_since is None:
            state.normal_since = now
        if now - state.normal_since < self.recovery_seconds:
            return

        duration = state.normal_since - state.firing_since
        state.firing = False
        state.normal_since = None
        if not self.notify_recovery:
            return
        _, label, unit, precision = self.CHECKS[key]
        threading.Thread(
            target=self._send_recovery,
            args=(notifier, label, value, threshold, unit, precision,
                  metrics_str, state.peak, duration),
            daemon=True,
        ).start()

    @staticmethod
    def _send_alert(notifier: Notifier, label: str, value: float,
                    threshold: float, unit: str, precision: int,
                    metrics_str: str,
                    hostname: Optional[str] = None,
                    sustained_desc: Optional[str] = None,
                    extra_info: Optional[Dict[str, str]] = None) -> None:
        host = hostname or socket.gethostname()
        curr_str = f"{value:.{precision}f}{unit}"
        thresh_str = f"{threshold:.{precision}f}{unit}"

        lines = [
            f"**System Health Alert: High {label}**\n",
            f"- **Host:** {host}",
            f"- **Metric:** {label}",
            f"- **Current Value:** **{curr_str}**",
            f"- **Threshold:** **{thresh_str}**",
        ]
        if sustained_desc:
            lines.append(f"- **Sustained Duration:** **{sustained_desc}**")
        if extra_info:
            for k, v in extra_info.items():
                lines.append(f"- **{k}:** {v}")
        lines.extend([
            "- **Status:** Threshold Exceeded",
            "",
            "**System Snapshot:**",
            f"```text\n{metrics_str}\n```",
        ])
        body = "\n".join(lines)
        notifier.send(f"⚠️ [{host}] NullGuard: High {label}", body)

    @staticmethod
    def _send_recovery(notifier: Notifier, label: str, value: float,
                       threshold: float, unit: str, precision: int,
                       metrics_str: str, peak: float, duration: float) -> None:
        host = socket.gethostname()
        body = "\n".join([
            f"**System Health Recovery: {label}**\n",
            f"- **Host:** {host}",
            f"- **Metric:** {label}",
            f"- **Current Value:** **{value:.{precision}f}{unit}**",
            f"- **Threshold:** **{threshold:.{precision}f}{unit}**",
            f"- **Peak Value:** **{peak:.{precision}f}{unit}**",
            f"- **Lasted:** **{format_duration(duration)}**",
            "- **Status:** Back to Normal",
            "",
            "**System Snapshot:**",
            f"```text\n{metrics_str}\n```",
        ])
        notifier.send(f"✅ [{host}] NullGuard: {label} back to normal", body)
