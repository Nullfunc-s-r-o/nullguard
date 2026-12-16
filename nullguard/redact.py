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
nullguard/redact.py — Mask credentials in text that leaves the host.

This is pattern matching, so it covers common formats only.
"""
import re

MASK = "[REDACTED]"

_SECRET_KEY = (
    r"(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key"
    r"|secret[_-]?key|private[_-]?key|client[_-]?secret)"
)

_VALUE = r"(?:\"[^\"\n]*\"|'[^'\n]*'|[^\s\"'&,;]+)"

_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    # PEM private keys, whole block or just the header line
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----(?:.*?-----END [A-Z ]*PRIVATE KEY-----|[^\n]*)", re.S), MASK),
    # user:password@ in URLs; the scheme length is bounded to keep long lines fast
    (re.compile(r"\b([a-z][a-z0-9+.-]{0,30}://)[^\s/@:'\"]*:[^\s/'\"]+@", re.I), rf"\1{MASK}@"),
    # HTTP credentials
    (re.compile(r"\b(authorization[\"']?\s*[:=]\s*[\"']?(?:(?:bearer|basic|token)\s+)?)[^\s\"',;]+", re.I), rf"\1{MASK}"),
    (re.compile(r"\b(bearer\s+)[A-Za-z0-9._~+/-]{16,}=*", re.I), rf"\1{MASK}"),
    (re.compile(r"\b((?:set-)?cookie:\s*)[^\n\"']+", re.I), rf"\1{MASK}"),
    # key=value and "key": "value"; the key may carry a prefix such as DB_PASSWORD.
    # A path after "=" is left alone, so sudo's PWD=/home/user stays readable.
    (re.compile(rf"({_SECRET_KEY}[\"']?\s*=\s*(?!/)|{_SECRET_KEY}[\"']:\s*){_VALUE}", re.I), rf"\1{MASK}"),
    # key: value is also how ordinary messages read ("token: expired"),
    # so the value must contain something other than letters.
    (re.compile(rf"({_SECRET_KEY}:\s+)(?=[\"']|[A-Za-z]*[^A-Za-z\s\"'&,;.:]){_VALUE}", re.I), rf"\1{MASK}"),
    # Well-known token formats
    (re.compile(r"\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]+"), MASK),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"), MASK),
    (re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{40,})"), MASK),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), MASK),
    (re.compile(r"\bAIza[\w-]{35}"), MASK),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"), MASK),
    (re.compile(r"(?<!\d)\d{8,10}:[A-Za-z0-9_-]{35}"), MASK),
)


def redact(text: str) -> str:
    """Return text with recognised credentials replaced by MASK."""
    for pattern, replacement in _RULES:
        text = pattern.sub(replacement, text)
    return text
