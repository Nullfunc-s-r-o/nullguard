import time

import pytest

from nullguard.redact import MASK, redact

# Built from parts so secret scanners do not flag the test file.
FAKE = "A1b2C3d4" * 5


@pytest.mark.parametrize("line, secret", [
    ("db connect failed: postgres://app:hunter2@db:5432/main", "hunter2"),
    ("redis://:p@ss-word@cache:6379 error", "p@ss-word"),
    ("error: Authorization: Bearer abc.def-123", "abc.def-123"),
    ("request failed, bearer " + FAKE, FAKE),
    ("error Cookie: session=abc123; theme=dark", "abc123"),
    ("login error password=hunter2 user=bob", "hunter2"),
    ("DB_PASSWORD='two words' rejected", "two words"),
    ('{"level":"error","client_secret":"s3cr3t"}', "s3cr3t"),
    ("GET /cb?access_token=xyz789&state=1 failed", "xyz789"),
    ("api_key: " + FAKE, FAKE),
    ("invalid key sk-" + FAKE, FAKE),
    ("push failed ghp_" + FAKE, FAKE),
    ("denied for AKIA" + "ABCDEFGH12345678", "ABCDEFGH12345678"),
    ("POST /bot123456789:" + FAKE[:35] + "/sendMessage failed", FAKE[:35]),
    ("-----BEGIN RSA PRIVATE KEY----- MIIEow", "MIIEow"),
])
def test_secret_is_masked(line, secret):
    result = redact(line)
    assert secret not in result
    assert MASK in result


@pytest.mark.parametrize("line", [
    "sshd[812]: Failed password for invalid user admin from 10.0.0.5 port 51022 ssh2",
    "pam_unix(passwd:chauthtok): authentication failure; uid=1000",
    "nginx: [error] connect() failed while connecting to upstream http://127.0.0.1:8080/",
    "systemd[1]: Failed to start systemd-ask-password-wall.service.",
    "sudo: bob : TTY=pts/0 ; PWD=/home/bob ; USER=root ; COMMAND=/bin/false",
    "failed to read /etc/passwd: Permission denied",
    "warning: secret: not found",
    "error: token: expired.",
    "kernel: segfault at 0 ip 00007f3a error 4 in libc.so.6",
])
def test_ordinary_lines_are_unchanged(line):
    assert redact(line) == line


def test_multiline_summary_keeps_other_lines():
    text = " - error token=abc\n - error disk full"
    assert redact(text) == f" - error token={MASK}\n - error disk full"


@pytest.mark.parametrize("line", ["a." * 20000, "a-" * 20000, "token" * 10000])
def test_long_lines_are_fast(line):
    start = time.perf_counter()
    redact(line)
    assert time.perf_counter() - start < 0.5
