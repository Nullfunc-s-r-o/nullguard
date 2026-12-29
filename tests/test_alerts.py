import json
import logging
import socket

import pytest
from typer.testing import CliRunner

from nullguard import alerts, cli
from nullguard.alerts import Notifier, last_alert
from nullguard.database import init_db

BOT_TOKEN = "123456789:" + "AbCdEfG" * 5
REAL_APPRISE = alerts.apprise.Apprise


class FakeApprise:
    """Stands in for apprise.Apprise. A URL with `bad` fails, one with `crash` raises."""

    service_name = "Telegram"

    def __init__(self):
        self.url = None

    def add(self, url):
        self.url = url
        return "://" in url

    def __getitem__(self, index):
        return self

    def notify(self, title, body, body_format):
        if "crash" in self.url:
            raise RuntimeError("boom")
        if "bad" in self.url:
            logging.getLogger("apprise").warning("Unauthorized for %s", BOT_TOKEN)
            return False
        return True


@pytest.fixture(autouse=True)
def fake_apprise(monkeypatch):
    monkeypatch.setattr(alerts.apprise, "Apprise", FakeApprise)


@pytest.fixture
def conn(tmp_path):
    connection = init_db(str(tmp_path / "state.db"))
    yield connection
    connection.close()


def test_delivery_is_recorded(conn):
    assert last_alert(conn) is None
    assert Notifier(["x://ok"], conn).send("t", "b") is None
    assert last_alert(conn)[1] is None


def test_failure_gives_the_reason_without_the_token(conn):
    error = Notifier(["x://ok", "x://bad"], conn).send("t", "b")
    assert error == "Telegram: Unauthorized for [REDACTED]"
    assert last_alert(conn)[1] == error


def test_reason_comes_from_the_real_library(monkeypatch):
    monkeypatch.setattr(alerts.apprise, "Apprise", REAL_APPRISE)
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))  # bound but not listening, so connections are refused
        error = Notifier([f"json://127.0.0.1:{unused.getsockname()[1]}/"]).send("t", "b")
    assert error.startswith("JSON: ")
    assert "onnection error" in error


def test_every_channel_is_tried():
    error = Notifier(["nonsense", "x://crash", "x://bad"]).send("t", "b")
    assert "URL 1 is not valid" in error
    assert "boom" in error
    assert "Unauthorized" in error


@pytest.mark.parametrize("alerting", [None, {"enabled": False, "urls": ["x://ok"]}, {"enabled": True}])
def test_no_notifier_when_alerting_is_off(alerting):
    assert Notifier.from_config({"alerting": alerting}) is None


@pytest.mark.parametrize("url, code, output, status", [
    ("x://ok", 0, "delivered", "Delivered"),
    ("x://bad", 1, "Telegram: Unauthorized", "Failed"),
])
def test_test_alert_command_and_status(tmp_path, url, code, output, status):
    config = tmp_path / "config.yaml"
    config.write_text(json.dumps({"alerting": {"enabled": True, "urls": [url]}}))
    db = str(tmp_path / "state.db")
    result = CliRunner().invoke(cli.app, ["test-alert", "--config", str(config), "--db", db])
    assert result.exit_code == code
    assert output in result.output
    assert status in CliRunner().invoke(cli.app, ["status", "--db", db]).output


def test_test_alert_says_when_alerting_is_off(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text("")
    result = CliRunner().invoke(
        cli.app, ["test-alert", "--config", str(config), "--db", str(tmp_path / "state.db")])
    assert result.exit_code == 1
    assert "Alerting is off" in result.output
