import io
import json

import pytest
from typer.testing import CliRunner

from nullguard import cli, updates
from nullguard.database import get_state, init_db
from nullguard.updates import UpdateChecker, UpdateError, fetch_latest_version, is_newer


class FakeNotifier:
    def __init__(self, delivered=True):
        self.delivered = delivered
        self.titles = []

    def send(self, title, body):
        self.titles.append(title)
        return None if self.delivered else "no network"


@pytest.fixture
def github(monkeypatch):
    """Serve the given tag names in place of the GitHub API."""
    def _serve(*names):
        body = json.dumps([{"name": n} for n in names]).encode()
        monkeypatch.setattr(updates.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(body))
    return _serve


@pytest.fixture
def conn(tmp_path):
    connection = init_db(str(tmp_path / "state.db"))
    yield connection
    connection.close()


@pytest.mark.parametrize("version, than, newer", [
    ("1.10.0", "1.9.9", True), ("1.1.0", "1.1.0", False), ("1.0.9", "1.1.0", False),
    ("2.0.0-rc1", "1.1.0", False),
])
def test_is_newer(version, than, newer):
    assert is_newer(version, than) is newer


def test_latest_version_is_the_highest_release_tag(github):
    github("v1.9.0", "v1.10.0", "v2.0.0-rc1", "nightly", "v1.2.0")
    assert fetch_latest_version() == "1.10.0"


def test_lookup_errors_are_reported(github, monkeypatch):
    github("nightly")
    with pytest.raises(UpdateError, match="No released version"):
        fetch_latest_version()

    def offline(*args, **kwargs):
        raise OSError("no network")
    monkeypatch.setattr(updates.urllib.request, "urlopen", offline)
    with pytest.raises(UpdateError, match="no network"):
        fetch_latest_version()


def test_each_release_is_announced_once(github, conn):
    ap = FakeNotifier()
    github("v99.0.0")
    UpdateChecker(conn, ap).check()
    UpdateChecker(conn, ap).check()
    github("v99.0.0", "v99.1.0")
    UpdateChecker(conn, ap).check()
    assert ["99.0.0" in ap.titles[0], "99.1.0" in ap.titles[1], len(ap.titles)] == [True, True, 2]
    assert updates.known_update(conn) == "99.1.0"


def test_undelivered_announcement_is_retried(github, conn):
    github("v99.0.0")
    UpdateChecker(conn, FakeNotifier(delivered=False)).check()
    assert get_state(conn, "announced_version") is None


def test_no_announcement_when_up_to_date(github, conn):
    ap = FakeNotifier()
    github("v" + updates.__version__)
    UpdateChecker(conn, ap).check()
    assert ap.titles == []
    assert updates.known_update(conn) is None


def test_check_runs_once_a_day_across_restarts(github, conn, monkeypatch):
    started = []
    monkeypatch.setattr(updates.threading, "Thread", lambda target, daemon: started.append(1) or
                        type("T", (), {"start": lambda self: target()})())
    github("v1.0.0")
    checker = UpdateChecker(conn, None)
    checker.poll()
    checker.poll()
    UpdateChecker(conn, None).poll()
    assert len(started) == 1


@pytest.fixture
def installed(monkeypatch):
    calls = []
    monkeypatch.setattr(updates, "can_self_update", lambda: True)
    monkeypatch.setattr(updates, "install", calls.append)
    monkeypatch.setattr(cli, "_daemon_alive", lambda: False)
    return calls


@pytest.mark.parametrize("args, answer, expected", [
    (["--check"], "", []), ([], "n\n", []), ([], "y\n", ["99.0.0"]), (["--yes"], "", ["99.0.0"]),
])
def test_update_installs_only_when_confirmed(github, installed, args, answer, expected):
    github("v99.0.0")
    result = CliRunner().invoke(cli.app, ["update", *args], input=answer)
    assert result.exit_code == 0
    assert installed == expected


def test_update_refuses_a_copy_it_did_not_install(github, installed, monkeypatch):
    monkeypatch.setattr(updates, "can_self_update", lambda: False)
    github("v99.0.0")
    result = CliRunner().invoke(cli.app, ["update", "--yes"])
    assert result.exit_code == 1
    assert installed == []
