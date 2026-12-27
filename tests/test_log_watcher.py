import os

import pytest

core = pytest.importorskip("nullguard_core")


def append(path, text):
    with open(path, "a") as f:
        f.write(text)


@pytest.fixture
def log(tmp_path):
    path = tmp_path / "app.log"
    path.write_text("old error\n")
    return path


def test_rotation_keeps_lines_from_both_files(log):
    watcher = core.LogWatcher(str(log), ["error"], 0)
    append(log, "error before rotation\n")
    os.rename(log, f"{log}.1")
    # Longer than the old file, so the size alone does not reveal the rotation.
    log.write_text("error after rotation\n" * 3)
    assert watcher.poll() == ["error before rotation"] + ["error after rotation"] * 3


def test_truncation_starts_over(log):
    watcher = core.LogWatcher(str(log), ["error"], 0)
    log.write_text("error\n")
    assert watcher.poll() == ["error"]


def test_partial_line_is_read_once_complete(log):
    watcher = core.LogWatcher(str(log), ["error"], 0)
    append(log, "error half")
    assert watcher.poll() == []
    append(log, " done\n")
    assert watcher.poll() == ["error half done"]
    assert watcher.poll() == []
