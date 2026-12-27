import pytest

from nullguard.config import check_log_config
from nullguard.rules import DEFAULT_SMART_REGEX, log_patterns


@pytest.mark.parametrize("log_cfg, expected", [
    ({"preset": "default"}, (DEFAULT_SMART_REGEX, "")),
    ({"preset": "default", "regex": "timeout"}, (DEFAULT_SMART_REGEX, "timeout")),
    ({"regex": "timeout"}, ("timeout", "")),
    ({}, (DEFAULT_SMART_REGEX, "")),
])
def test_log_patterns(log_cfg, expected):
    assert log_patterns(log_cfg) == expected


def test_unknown_preset_is_rejected():
    with pytest.raises(ValueError, match="Unknown preset 'defualt'"):
        check_log_config({"logs": [{"path": "/x", "preset": "defualt"}]})


def test_watcher_matches_either_pattern(tmp_path):
    core = pytest.importorskip("nullguard_core")
    log = tmp_path / "app.log"
    log.write_text("")
    watcher = core.LogWatcher(str(log), "(?i)error", 0, "Timeout")
    log.write_text("ERROR one\nTimeout two\ntimeout three\n")
    # The preset's (?i) does not spread to the extra pattern.
    assert watcher.poll() == ["ERROR one", "Timeout two"]
