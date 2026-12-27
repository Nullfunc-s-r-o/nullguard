import pytest

from nullguard import throttle
from nullguard.rules import get_log_hash
from nullguard.throttle import LogAlertCooldown


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(throttle.time, "time", lambda: now[0])
    return now


def test_repeat_is_suppressed_and_counted(clock):
    cooldown = LogAlertCooldown(300)
    assert cooldown.check("/a", {"x": 1}) == 0
    clock[0] += 100
    assert cooldown.check("/a", {"x": 4}) is None
    clock[0] += 100
    assert cooldown.check("/a", {"x": 1}) is None
    clock[0] += 100
    assert cooldown.check("/a", {"x": 1}) == 5
    assert cooldown.check("/a", {"x": 1}) is None


def test_new_line_or_other_file_alerts_at_once(clock):
    cooldown = LogAlertCooldown(300)
    cooldown.check("/a", {"x": 1})
    assert cooldown.check("/a", {"x": 1, "y": 1}) == 0
    assert cooldown.check("/b", {"x": 1}) == 0


def test_zero_turns_the_cooldown_off(clock):
    cooldown = LogAlertCooldown(0)
    assert [cooldown.check("/a", {"x": 1}) for _ in range(3)] == [0, 0, 0]


def test_old_lines_are_forgotten(clock):
    cooldown = LogAlertCooldown(300)
    cooldown.check("/a", {"x": 1})
    clock[0] += LogAlertCooldown.FORGET_AFTER
    cooldown.check("/a", {"y": 1})
    assert len(cooldown._lines) == 1


@pytest.mark.parametrize("a, b", [
    ("Dec 27 10:00:01 web app[12]: error id 77", "Dec 27 11:30:59 web app[9871]: error id 4"),
    ("2026/12/27 12:34:56 [error] 8#8: *34 upstream", "2026/12/27 13:01:07 [error] 9#9: *71 upstream"),
    ("[27/Dec/2026:12:34:56 +0100] error", "[28/Dec/2026:01:02:03 +0100] error"),
    ("Failed password for root from 10.0.0.5 port 51022", "Failed password for root from 10.0.0.5 port 40100"),
    ("error: reset by 10.0.0.5:51022", "error: reset by 10.0.0.5:40100"),
])
def test_ephemeral_numbers_do_not_matter(a, b):
    assert get_log_hash(a) == get_log_hash(b)


@pytest.mark.parametrize("a, b", [
    ("app: Main process exited, code=exited, status=1/FAILURE", "app: Main process exited, code=exited, status=203/EXEC"),
    ("exited with code 1", "exited with code 137"),
    ("killed by signal 9", "killed by signal 11"),
    ("connect to 10.0.0.5:5432 failed", "connect to 10.0.0.5:6379 failed"),
    ("connect to localhost:5432 failed", "connect to localhost:6379 failed"),
    ("connect to postgres://db:5432/x failed", "connect to postgres://db:5433/x failed"),
])
def test_codes_and_server_ports_tell_failures_apart(a, b):
    assert get_log_hash(a) != get_log_hash(b)
