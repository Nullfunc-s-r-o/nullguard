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
nullguard/paths.py — Default locations of the config, database and PID file.
"""
import os

NULLGUARD_DIR = os.path.expanduser("~/.nullguard")
os.makedirs(NULLGUARD_DIR, exist_ok=True)

DEFAULT_CONFIG_PATH = os.environ.get("NULLGUARD_CONFIG", os.path.join(NULLGUARD_DIR, "config.yaml"))
DEFAULT_DB_PATH     = os.environ.get("NULLGUARD_DB",     os.path.join(NULLGUARD_DIR, "nullguard_state.db"))
PID_FILE            = os.environ.get("NULLGUARD_PID",    os.path.join(NULLGUARD_DIR, "nullguard.pid"))
