from __future__ import annotations

from vaultsafe_client import cli


def test_require_strong_password_reports_each_issue(capsys) -> None:
    assert cli.require_strong_password("weak", "alice") is False
    assert capsys.readouterr().err.splitlines() == [
        "error: password too short (minimum 12 characters)",
        "error: password needs more character variety (lower, upper, digit, symbol)",
    ]

    assert cli.require_strong_password("StrongP@ss1234", "bob") is True
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""
