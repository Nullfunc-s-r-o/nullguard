import pytest
from typer.testing import CliRunner

from nullguard import cli


@pytest.fixture
def daemon(monkeypatch):
    """Record what restart does instead of touching a real daemon."""
    calls = []
    monkeypatch.setattr(cli, "_daemon_alive", lambda: "running" in calls)
    monkeypatch.setattr(cli, "_read_pid", lambda: 42)
    monkeypatch.setattr(cli, "_stop_daemon", lambda pid: calls.append("stop"))
    monkeypatch.setattr(cli, "_launch_daemon", lambda config, db: calls.append("launch"))
    return calls


def restart(tmp_path, text):
    config = tmp_path / "config.yaml"
    config.write_text(text)
    return CliRunner().invoke(cli.app, ["restart", "--config", str(config)])


def test_restart_stops_then_starts(tmp_path, daemon):
    daemon.append("running")
    assert restart(tmp_path, "").exit_code == 0
    assert daemon == ["running", "stop", "launch"]


def test_restart_starts_a_stopped_daemon(tmp_path, daemon):
    assert restart(tmp_path, "").exit_code == 0
    assert daemon == ["launch"]


def test_restart_leaves_the_daemon_alone_on_a_config_error(tmp_path, daemon):
    daemon.append("running")
    result = restart(tmp_path, "alertin: {}")
    assert result.exit_code == 1
    assert "did you mean `alerting`" in result.output
    assert daemon == ["running"]
