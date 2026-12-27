import re

import pytest

from nullguard.rules import DEFAULT_SMART_REGEX, compile_ignore, filter_events

OOM_LINES = [
    "kernel: Out of memory: Killed process 812 (java) total-vm:8123456kB",
    "kernel: Memory cgroup out of memory: Killed process 812 (node) total-vm:912345kB",
    "kernel: java invoked oom-killer: gfp_mask=0x140cca, order=0, oom_score_adj=0",
    "systemd[1]: app.service: A process of this unit has been killed by the OOM killer.",
    "systemd-oomd[512]: Killed /system.slice/app.service due to memory pressure for "
    "/system.slice being 61.20% > 50.00% for > 20s with reclaim activity",
]

ROUTINE_LINES = [
    "systemd[1]: Starting systemd-oomd.service - Userspace Out-Of-Memory (OOM) Killer...",
    "systemd[1]: Started systemd-oomd.service - Userspace Out-Of-Memory (OOM) Killer.",
    "kernel: Memory: 16211200K/16775804K available",
    "kernel: [  812]     0   812    12345     678    98304        0             0 java",
]


@pytest.mark.parametrize("line", OOM_LINES)
def test_oom_kill_matches_and_cannot_be_ignored(line):
    assert re.search(DEFAULT_SMART_REGEX, line)
    ignore = compile_ignore({"path": "/x", "preset": "default", "ignore": "kernel|systemd"})
    assert filter_events([line], ignore) == [line]


@pytest.mark.parametrize("line", ROUTINE_LINES)
def test_routine_memory_line_does_not_match(line):
    assert not re.search(DEFAULT_SMART_REGEX, line)


@pytest.mark.parametrize("line", OOM_LINES)
def test_cpp_watcher_matches(tmp_path, line):
    core = pytest.importorskip("nullguard_core")
    log = tmp_path / "syslog"
    log.write_text("")
    watcher = core.LogWatcher(str(log), [DEFAULT_SMART_REGEX], 0)
    log.write_text(line + "\n")
    assert watcher.poll() == [line]
