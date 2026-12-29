import pathlib

import pytest

from nullguard.config import check_config, load_config

ROOT = pathlib.Path(__file__).parent.parent


def load(tmp_path, text):
    path = tmp_path / "config.yaml"
    path.write_text(text)
    config = load_config(str(path))
    check_config(config)
    return config


def test_example_config_is_valid():
    check_config(load_config(str(ROOT / "config.example.yaml")))


def test_empty_file_and_empty_sections_mean_defaults(tmp_path):
    assert load(tmp_path, "") == {}
    assert load(tmp_path, "alerting:\nlogs:\nhealth_alerts:\n  thresholds:\n") == {
        "health_alerts": {}
    }


@pytest.mark.parametrize("config, message", [
    (["a"], "key: value"),
    ({"log_alert": {}}, "unknown setting `log_alert` in the config; did you mean `log_alerts`"),
    ({"health_alerts": {"thresholds": {"cpuu": 1}}}, "`cpuu` in health_alerts.thresholds"),
    ({"health_alerts": {"thresholds": {"cpu": 0}}}, "`health_alerts.thresholds.cpu` must be above 0"),
    ({"health_alerts": {"cooldown_seconds": "5m"}}, "`health_alerts.cooldown_seconds` must be a"),
    ({"health_alerts": {"thresholds": {"cpu": "0,5"}}}, "write it with a dot: 0.5"),
    ({"health_alerts": {"recovery_seconds": -1}}, "must be a number, 0 or more, got -1"),
    ({"health_alerts": {"notify_recovery": "false"}}, "must be true or false"),
    ({"alerting": {"urls": "tgram://a/b"}}, "`alerting.urls` must be a list"),
    ({"alerting": ["tgram://a/b"]}, "`alerting` must contain"),
    ({"logs": {"path": "/x"}}, "`logs` must be a list"),
    ({"logs": ["/var/log/syslog"]}, "needs a `path:` key"),
    ({"logs": [{"ignore": ["a"]}]}, "needs a `path:` key"),
    ({"logs": [{"path": "/x", "ignor": "a"}]}, "`ignor` in log /x; did you mean `ignore`"),
])
def test_bad_config_names_the_setting(config, message):
    with pytest.raises(ValueError, match=message):
        check_config(config)


@pytest.mark.parametrize("key", ["regex", "ignore"])
@pytest.mark.parametrize("value", ["timeout", ["timeout", r"(?i)my-app\.service"]])
def test_both_pattern_settings_take_one_or_a_list(key, value):
    check_config({"logs": [{"path": "/x", key: value}]})


@pytest.mark.parametrize("key", ["regex", "ignore"])
@pytest.mark.parametrize("pattern", [5, True, "", "(", "[[:alpha:]]"])
def test_both_pattern_settings_reject_the_same(key, pattern):
    with pytest.raises(ValueError, match=f"Invalid {key} .* for log /x"):
        check_config({"logs": [{"path": "/x", key: pattern}]})


@pytest.mark.parametrize("key", ["regex", "ignore"])
def test_patterns_must_compile_in_the_cpp_engine_too(key):
    pytest.importorskip("nullguard_core")
    with pytest.raises(ValueError, match="lookbehind"):
        check_config({"logs": [{"path": "/x", key: "(?<=a)b"}]})
