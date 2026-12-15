import pathlib
import re

import pytest

from nullguard.shared import (
    DEFAULT_IGNORE_PATTERNS,
    DEFAULT_SMART_REGEX,
    check_log_config,
    compile_ignore,
    filter_events,
)

UNIT = "update-notifier-download.service"
DESC = "Download data for packages that failed at package install time"
PREFIX = "2026-12-14T11:40:51.310801+00:00 host systemd[1]: "
DEFAULT = {"path": "/var/log/syslog", "preset": "default"}


@pytest.mark.parametrize("message", [
    f"Starting {UNIT} - {DESC}...",
    f"Finished {UNIT} - {DESC}.",
    f"Starting {DESC}...",
    f"Finished {DESC}.",
    f"Started update-notifier-download.timer - {DESC}.",
    f"Stopped update-notifier-download.timer - {DESC}.",
    f"Stopping {UNIT} - {DESC}...",
    f"Started {DESC}.",
])
def test_routine_lines_are_ignored_by_default(message: str) -> None:
    line = PREFIX + message
    assert re.search(DEFAULT_SMART_REGEX, line)
    assert filter_events([line], compile_ignore(DEFAULT)) == []


@pytest.mark.parametrize("message", [
    f"Failed to start {UNIT} - {DESC}.",
    f"Failed to start {DESC}.",
    f"{UNIT}: Failed with result 'exit-code'.",
])
def test_real_failures_still_pass(message: str) -> None:
    line = PREFIX + message
    assert filter_events([line], compile_ignore(DEFAULT)) == [line]


@pytest.mark.parametrize("ignore", ["noisy", ["noisy"]])
def test_user_patterns_add_to_builtin(ignore: str | list[str]) -> None:
    patterns = compile_ignore({**DEFAULT, "ignore": ignore})
    events = ["noisy error", f"{PREFIX}Starting {UNIT} - {DESC}...", "disk error"]
    assert filter_events(events, patterns) == ["disk error"]


def test_custom_regex_gets_no_builtin_patterns() -> None:
    assert compile_ignore({"path": "/x", "regex": "boom"}) == []


def test_invalid_pattern_names_log_and_pattern() -> None:
    with pytest.raises(ValueError, match=r"'\(' for log /var/log/syslog"):
        compile_ignore({**DEFAULT, "ignore": ["("]})


@pytest.mark.parametrize("message", [
    f"systemd[1]: Failed to start {UNIT} - {DESC}.",
    f"systemd[1]: Dependency failed for {UNIT}.",
    f"systemd[1]: {UNIT}: Failed with result 'exit-code'.",
    f"systemd[1]: Unit {UNIT} entered failed state.",
    "kernel: Out of memory: Killed process 42 (python3) total-vm:100kB, oom_score_adj:0",
    "kernel: app[42]: segfault at 0 ip 0000 error 4",
    "kernel: Kernel panic - not syncing: Fatal exception",
    "systemd-coredump[7]: Process 42 (app) of user 0 dumped core.",
])
def test_ignore_cannot_hide_protected_failures(message: str) -> None:
    line = f"t host {message}"
    patterns = compile_ignore({**DEFAULT, "ignore": [r"host", r"error|fail"]})
    assert filter_events([line], patterns) == [line]


def test_builtin_does_not_match_a_quoted_routine_line() -> None:
    line = f't host app: error: saw "systemd[1]: Starting {DESC}..." in input'
    assert filter_events([line], compile_ignore(DEFAULT)) == [line]


@pytest.mark.parametrize("pattern", ["", ".*", "x?"])
def test_pattern_matching_everything_is_rejected(pattern: str) -> None:
    with pytest.raises(ValueError, match="empty line"):
        compile_ignore({**DEFAULT, "ignore": [pattern]})


@pytest.mark.parametrize("ignore", [5, {"a": "b"}])
def test_wrong_ignore_type_is_rejected(ignore: object) -> None:
    with pytest.raises(ValueError, match="string or a list"):
        compile_ignore({**DEFAULT, "ignore": ignore})


@pytest.mark.parametrize("message", [
    f"Failed to start {UNIT} - {DESC}.",
    f"Failed to start {DESC}.",
    f"Dependency failed for {UNIT} - {DESC}.",
    f"{UNIT}: Failed with result 'exit-code'.",
    f"{UNIT}: Failed with result 'timeout'.",
    f"{UNIT}: Failed with result 'oom-kill'.",
    f"{UNIT}: Failed with result 'start-limit-hit'.",
    f"{UNIT}: Main process exited, code=exited, status=1/FAILURE",
    f"{UNIT}: Start request repeated too quickly.",
    f"Unit {UNIT} entered failed state.",
])
def test_builtin_patterns_alone_never_match_failures(message: str) -> None:
    # Bypasses the protected list, so a too-broad built-in cannot hide behind it.
    assert not any(re.search(p, PREFIX + message) for p in DEFAULT_IGNORE_PATTERNS)


@pytest.mark.parametrize("config", [
    {},
    {"logs": None},
    {"logs": [{"path": "/x"}]},
    {"logs": [{"path": "/x", "preset": "default", "regex": "("}]},
    {"logs": [{"ignore": ["("]}]},
])
def test_configs_the_daemon_accepts_stay_valid(config: dict[str, object]) -> None:
    check_log_config(config)


@pytest.mark.parametrize(("config", "message"), [
    (["a"], "key: value"),
    ({"logs": ["/var/log/syslog"]}, "needs a `path:` key"),
    ({"logs": [{"path": "/x", "ignore": [True]}]}, "single quotes"),
    ({"logs": [{"path": "/x", "regex": 5}]}, "Invalid regex 5 for log /x"),
])
def test_bad_config_has_a_clear_error(config: object, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        check_log_config(config)


def test_custom_regex_is_checked_with_the_daemon_engine() -> None:
    pytest.importorskip("nullguard_core")
    check_log_config({"logs": [{"path": "/x", "regex": "(?i)boom|bang"}]})
    with pytest.raises(ValueError, match=r"Invalid regex '\(boom' for log /x"):
        check_log_config({"logs": [{"path": "/x", "regex": "(boom"}]})


def test_regex_check_does_not_run_code_from_current_directory(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("nullguard_core")
    marker = tmp_path / "ran"
    (tmp_path / "nullguard_core.py").write_text(f"open({str(marker)!r}, 'w')")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError, match="Invalid regex"):
        check_log_config({"logs": [{"path": "/x", "regex": "(boom"}]})
    assert not marker.exists()
