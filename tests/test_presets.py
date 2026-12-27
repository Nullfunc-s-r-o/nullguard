import pytest

from nullguard.config import check_config
from nullguard.rules import DEFAULT_SMART_REGEX, log_patterns


@pytest.mark.parametrize("log_cfg, expected", [
    ({"preset": "default"}, [DEFAULT_SMART_REGEX]),
    ({"preset": "default", "regex": "timeout"}, [DEFAULT_SMART_REGEX, "timeout"]),
    ({"regex": "timeout"}, ["timeout"]),
    ({"regex": ["a", "b"]}, ["a", "b"]),
    ({}, [DEFAULT_SMART_REGEX]),
])
def test_log_patterns(log_cfg, expected):
    assert log_patterns(log_cfg) == expected


def test_unknown_preset_is_rejected():
    with pytest.raises(ValueError, match="Unknown preset 'defualt'"):
        check_config({"logs": [{"path": "/x", "preset": "defualt"}]})


def test_watcher_matches_any_pattern(tmp_path):
    core = pytest.importorskip("nullguard_core")
    log = tmp_path / "app.log"
    log.write_text("")
    watcher = core.LogWatcher(str(log), ["(?i)error", "Timeout"], 0)
    log.write_text("ERROR one\nTimeout two\ntimeout three\n")
    # One pattern's (?i) does not spread to the others.
    assert watcher.poll() == ["ERROR one", "Timeout two"]
