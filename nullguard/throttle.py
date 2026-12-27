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
nullguard/throttle.py — Rate limits for LLM calls and repeated log alerts.
"""
import threading
import time
from dataclasses import dataclass
from typing import Dict, Optional


class LLMThrottle:
    """Thread-safe token-bucket rate limiter for LLM API calls."""

    def __init__(self, min_interval: float = 30.0, burst: int = 3):
        self.min_interval = min_interval
        self.burst = burst
        self._tokens = float(burst)
        self._last_refill = time.time()
        self._lock = threading.Lock()

    def acquire(self) -> bool:
        with self._lock:
            now = time.time()
            elapsed = now - self._last_refill
            self._tokens = min(self.burst, self._tokens + elapsed / self.min_interval)
            self._last_refill = now
            if self._tokens >= 1.0:
                self._tokens -= 1.0
                return True
            return False


@dataclass
class _LineState:
    alerted_at: float
    suppressed: int = 0


class LogAlertCooldown:
    """Decides whether a log incident is new or repeats lines that were just alerted."""

    # Lines not alerted for this long are forgotten, with their suppressed count.
    FORGET_AFTER = 24 * 3600

    def __init__(self, cooldown_seconds: float = 300):
        self.cooldown = cooldown_seconds
        self._lines: Dict[tuple[str, str], _LineState] = {}

    def check(self, path: str, counts: Dict[str, int]) -> Optional[int]:
        """
        Take the line hashes of one incident with their counts. Return None to suppress
        its alert, or the number of repeated lines suppressed since the last one.
        """
        now = time.time()
        max_age = max(self.cooldown, self.FORGET_AFTER)
        self._lines = {k: v for k, v in self._lines.items() if now - v.alerted_at < max_age}

        known = {h: self._lines.get((path, h)) for h in counts}
        if all(st and now - st.alerted_at < self.cooldown for st in known.values()):
            for h, st in known.items():
                st.suppressed += counts[h]
            return None

        suppressed = sum(st.suppressed for st in known.values() if st)
        for h in counts:
            self._lines[(path, h)] = _LineState(now)
        return suppressed
