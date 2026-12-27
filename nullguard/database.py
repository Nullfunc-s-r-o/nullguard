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
nullguard/database.py — SQLite state shared by the daemon (writer) and the TUI (reader).
"""
import sqlite3
import threading
import time
from typing import Dict, Optional

from nullguard.paths import DEFAULT_DB_PATH

# The daemon shares one connection between its main loop and incident threads.
_db_lock = threading.Lock()


def init_db(db_path: str = DEFAULT_DB_PATH) -> sqlite3.Connection:
    """
    Open (or create) the SQLite state database.
    Uses WAL mode so the TUI can read while the daemon writes concurrently.
    """
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS log_state (
            path     TEXT PRIMARY KEY,
            position INTEGER
        );
        CREATE TABLE IF NOT EXISTS incidents (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            ts          REAL    NOT NULL,
            path        TEXT    NOT NULL,
            summary     TEXT    NOT NULL,
            metrics_str TEXT    NOT NULL,
            analysis    TEXT    NOT NULL DEFAULT '⏳ Analyzing...',
            event_count INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS app_state (
            key   TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS metrics_snapshot (
            id              INTEGER PRIMARY KEY CHECK (id = 1),
            ts              REAL,
            cpu             REAL,
            ram             REAL,
            disk_used       REAL,
            disk_total      REAL,
            swap            REAL,
            load_1m         REAL,
            load_5m         REAL,
            load_15m        REAL,
            total_processes INTEGER,
            zombie_processes INTEGER,
            containers_run  INTEGER,
            containers_total INTEGER,
            metrics_str     TEXT
        );
    """)
    conn.commit()
    return conn


def get_state(conn: sqlite3.Connection, key: str) -> Optional[str]:
    with _db_lock:
        row = conn.execute("SELECT value FROM app_state WHERE key=?", (key,)).fetchone()
    return row[0] if row else None


def set_state(conn: sqlite3.Connection, key: str, value: str) -> None:
    with _db_lock:
        conn.execute(
            "INSERT INTO app_state (key, value) VALUES (?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
        conn.commit()


def get_last_position(conn: sqlite3.Connection, path: str) -> int:
    row = conn.execute("SELECT position FROM log_state WHERE path=?", (path,)).fetchone()
    return row[0] if row else 0


def save_last_position(conn: sqlite3.Connection, path: str, position: int) -> None:
    with _db_lock:
        conn.execute(
            "INSERT INTO log_state (path, position) VALUES (?,?) "
            "ON CONFLICT(path) DO UPDATE SET position=excluded.position",
            (path, position),
        )
        conn.commit()


def save_metrics_snapshot(conn: sqlite3.Connection, metrics: Dict[str, float],
                           metrics_str: str, docker_run: int, docker_total: int) -> None:
    with _db_lock:
        conn.execute("""
            INSERT INTO metrics_snapshot
                (id,ts,cpu,ram,disk_used,disk_total,swap,load_1m,load_5m,load_15m,
                 total_processes,zombie_processes,containers_run,containers_total,metrics_str)
            VALUES (1,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                ts=excluded.ts, cpu=excluded.cpu, ram=excluded.ram,
                disk_used=excluded.disk_used, disk_total=excluded.disk_total,
                swap=excluded.swap, load_1m=excluded.load_1m, load_5m=excluded.load_5m,
                load_15m=excluded.load_15m, total_processes=excluded.total_processes,
                zombie_processes=excluded.zombie_processes,
                containers_run=excluded.containers_run,
                containers_total=excluded.containers_total,
                metrics_str=excluded.metrics_str
        """, (
            time.time(),
            metrics.get("cpu_usage_percent", 0),
            metrics.get("ram_usage_percent", 0),
            metrics.get("disk_used_percent", 0),
            metrics.get("disk_total_gb", 0),
            metrics.get("swap_used_percent", 0),
            metrics.get("load_1m", 0),
            metrics.get("load_5m", 0),
            metrics.get("load_15m", 0),
            int(metrics.get("total_processes", 0)),
            int(metrics.get("zombie_processes", 0)),
            docker_run,
            docker_total,
            metrics_str,
        ))
        conn.commit()


def insert_incident(conn: sqlite3.Connection, path: str, summary: str,
                    metrics_str: str, count: int) -> int:
    with _db_lock:
        cur = conn.execute(
            "INSERT INTO incidents (ts,path,summary,metrics_str,event_count) VALUES (?,?,?,?,?)",
            (time.time(), path, summary, metrics_str, count),
        )
        conn.commit()
        return cur.lastrowid


def update_incident_analysis(conn: sqlite3.Connection, incident_id: int, analysis: str) -> None:
    with _db_lock:
        conn.execute("UPDATE incidents SET analysis=? WHERE id=?", (analysis, incident_id))
        conn.commit()
