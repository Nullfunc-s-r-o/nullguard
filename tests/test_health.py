import pytest

from nullguard import health
from nullguard.database import init_db
from nullguard.health import SystemHealthMonitor, format_duration


class FakeNotifier:
    def __init__(self):
        self.sent = []

    def send(self, title, body):
        self.sent.append((title, body))


class InlineThread:
    """Runs the target at once, so that the order of messages is fixed."""

    def __init__(self, target, args, daemon):
        self.start = lambda: target(*args)


@pytest.fixture
def run(monkeypatch):
    """Feed one CPU value per second to a monitor and return the titles it sent."""
    clock = [1000.0]
    monkeypatch.setattr(health.time, "time", lambda: clock[0])
    monkeypatch.setattr(health.threading, "Thread", InlineThread)

    def _run(values, load_5m=5.0, thresholds=None, **options):
        ap = FakeNotifier()
        monitor = SystemHealthMonitor(
            thresholds or {"cpu": 85.0}, **{"recovery_seconds": 10, **options})
        for value in values:
            monitor.check({"cpu_usage_percent": value, "load_5m": load_5m}, ap, "snapshot")
            clock[0] += 1
        return ap.sent

    return _run


def kinds(sent):
    return ["recovery" if "back to normal" in title else "alert" for title, _ in sent]


def test_alert_is_followed_by_one_recovery(run):
    sent = run([90, 97.4, 90, 90] + [20] * 30)
    assert kinds(sent) == ["alert", "recovery"]
    assert "97.4%" in run([90, 90, 90, 97.4] + [20] * 11)[1][1]


def test_no_recovery_without_an_alert(run):
    assert run([90, 90] + [20] * 30) == []


def test_short_dips_do_not_count_as_recovery(run):
    assert kinds(run(([90] * 5 + [20] * 5) * 6)) == ["alert"]


def test_recovery_can_be_turned_off(run):
    assert kinds(run([90] * 3 + [20] * 30, notify_recovery=False)) == ["alert"]


def test_high_cpu_under_the_load_gate_is_not_a_recovery(monkeypatch, run):
    ap = FakeNotifier()
    clock = [0.0]
    monkeypatch.setattr(health.time, "time", lambda: clock[0])
    monitor = SystemHealthMonitor({"cpu": 85.0}, min_load_5m=1.0, recovery_seconds=10)
    for load_5m in [2.0] * 3 + [0.5] * 30:
        monitor.check({"cpu_usage_percent": 95, "load_5m": load_5m}, ap, "snapshot")
        clock[0] += 1
    assert kinds(ap.sent) == ["alert"]


def test_alert_repeats_after_the_cooldown(run):
    assert kinds(run([90] * 25, cooldown_seconds=10)) == ["alert"] * 3


@pytest.fixture
def conn(tmp_path):
    connection = init_db(str(tmp_path / "state.db"))
    yield connection
    connection.close()


def test_open_alert_survives_a_restart(run, conn):
    assert kinds(run([90, 90, 90, 97.4], conn=conn)) == ["alert"]
    # The cooldown survives too: the breach that is already known alerts no second time.
    assert run([90] * 5, conn=conn) == []
    sent = run([20] * 30, conn=conn)
    assert kinds(sent) == ["recovery"]
    assert "97.4%" in sent[0][1]
    assert run([20] * 30, conn=conn) == []


def test_new_threshold_alerts_at_once_after_a_restart(run, conn):
    assert kinds(run([90] * 4, conn=conn)) == ["alert"]
    assert kinds(run([50] * 4, thresholds={"cpu": 40.0}, conn=conn)) == ["alert"]


def test_removed_metric_is_forgotten(run, conn):
    run([90] * 4, conn=conn)
    assert run([20] * 30, thresholds={"ram": 90.0}, conn=conn) == []


@pytest.mark.parametrize("seconds, text", [
    (45, "45s"), (59.7, "59s"), (60, "1 min"), (725, "12 min"), (7500, "2 h 5 min"),
])
def test_format_duration(seconds, text):
    assert format_duration(seconds) == text
