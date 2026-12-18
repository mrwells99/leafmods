import subprocess
from unittest.mock import Mock, call

import pytest


SCAN_ERROR = "File could not be scanned. Try again later."


@pytest.mark.parametrize(("result", "expected"), [
    (0, (True, None)),
    (1, (False, "Potential security threat detected")),
    (2, (False, SCAN_ERROR)),
    (subprocess.TimeoutExpired("clamdscan", 7), (False, SCAN_ERROR)),
    (PermissionError(), (False, SCAN_ERROR)),
])
def test_clam_scan_fails_closed(app_module, monkeypatch, result, expected):
    monkeypatch.setenv("ALLOW_UNSCANNED_UPLOADS", "1")
    run = Mock()
    if isinstance(result, Exception):
        run.side_effect = result
    else:
        run.return_value = subprocess.CompletedProcess([], result)
    monkeypatch.setattr(subprocess, "run", run)
    assert app_module.clam_scan("mod.zip", timeout=7) == expected
    run.assert_called_once_with(
        ["clamdscan", "--no-summary", "--fdpass", "mod.zip"],
        capture_output=True, text=True, timeout=7,
    )


def test_clam_scan_missing_binaries(app_module, monkeypatch, caplog):
    run = Mock(side_effect=[FileNotFoundError(), subprocess.CompletedProcess([], 0)])
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.delenv("ALLOW_UNSCANNED_UPLOADS", raising=False)
    assert app_module.clam_scan("mod.zip", timeout=7) == (True, None)
    assert run.call_args_list == [
        call(["clamdscan", "--no-summary", "--fdpass", "mod.zip"],
             capture_output=True, text=True, timeout=7),
        call(["clamscan", "--no-summary", "--max-filesize=200M", "--max-scansize=200M", "mod.zip"],
             capture_output=True, text=True, timeout=7),
    ]

    run.side_effect = FileNotFoundError()
    assert app_module.clam_scan("mod.zip") == (False, SCAN_ERROR)
    monkeypatch.setenv("ALLOW_UNSCANNED_UPLOADS", "1")
    assert app_module.clam_scan("mod.zip") == (True, "scan skipped")
    assert "Skipping malware scan" in caplog.text

    monkeypatch.setattr(app_module, "env", "production")
    assert app_module.clam_scan("mod.zip") == (False, SCAN_ERROR)
