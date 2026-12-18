import importlib
import hashlib
import os
import re
import sys
import subprocess
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, call
from zipfile import ZIP_DEFLATED, ZipFile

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
    assert importlib.import_module("leafmods.services.scanning").clam_scan("mod.zip", timeout=7) == expected
    run.assert_called_once_with(
        ["clamdscan", "--no-summary", "--fdpass", "mod.zip"],
        capture_output=True, text=True, timeout=7,
    )


def test_clam_scan_missing_binaries(app_module, monkeypatch, caplog):
    run = Mock(side_effect=[FileNotFoundError(), subprocess.CompletedProcess([], 0)])
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.delenv("ALLOW_UNSCANNED_UPLOADS", raising=False)
    assert importlib.import_module("leafmods.services.scanning").clam_scan("mod.zip", timeout=7) == (True, None)
    assert run.call_args_list == [
        call(["clamdscan", "--no-summary", "--fdpass", "mod.zip"],
             capture_output=True, text=True, timeout=7),
        call(["clamscan", "--no-summary", "--max-filesize=200M", "--max-scansize=200M", "mod.zip"],
             capture_output=True, text=True, timeout=7),
    ]

    run.side_effect = FileNotFoundError()
    assert importlib.import_module("leafmods.services.scanning").clam_scan("mod.zip") == (False, SCAN_ERROR)
    monkeypatch.setenv("ALLOW_UNSCANNED_UPLOADS", "1")
    assert importlib.import_module("leafmods.services.scanning").clam_scan("mod.zip") == (True, "scan skipped")
    assert "Skipping malware scan" in caplog.text

    monkeypatch.setattr(importlib.import_module("leafmods.services.scanning"), "env", "production")
    assert importlib.import_module("leafmods.services.scanning").clam_scan("mod.zip") == (False, SCAN_ERROR)


@pytest.mark.parametrize("problem", ["extension", "invalid", "corrupt", "disallowed", "scan", "duplicate", None])
def test_edit_zip_validation(logged_in_client, app_module, monkeypatch, db, problem):
    archive = BytesIO()
    if problem == "invalid":
        archive.write(b"not a zip")
    else:
        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as zip_file:
            zip_file.writestr("bad.EXE" if problem == "disallowed" else "readme.txt", "Replacement")
        if problem == "corrupt":
            # Skip the 30-byte local header and filename to invalidate the deflate block.
            archive.seek(30 + len("readme.txt"))
            archive.write(b"\xff")
    digest = hashlib.sha256(archive.getvalue()).hexdigest()
    archive.seek(0)

    if problem == "duplicate":
        with app_module.app.app_context():
            from db import get_db_connection
            with get_db_connection() as connection, connection.cursor() as cursor:
                cursor.execute("UPDATE mods SET file_hash=%s WHERE id=2", (digest,))
                connection.commit()
    if problem == "scan":
        monkeypatch.setattr(importlib.import_module("leafmods.services.scanning"), "clam_scan", lambda *args, **kwargs: (False, SCAN_ERROR))

    storage = Mock(return_value="https://files.example.test/replacement.zip")
    monkeypatch.setattr(importlib.import_module("leafmods.services.storage"), "upload_to_b2", storage)
    response = logged_in_client.post("/edit/1", data={
        "mod_name": "Changed title",
        "mod_file": (archive, "replacement.txt" if problem == "extension" else "replacement.zip"),
    })
    assert response.status_code == 302
    row, = db("SELECT title, file_url, file_hash FROM mods WHERE id=1")
    if problem:
        assert response.location == "/edit/1"
        assert row == {
            "title": "Example Mod",
            "file_url": "https://files.example.test/first.zip",
            "file_hash": None,
        }
        storage.assert_not_called()
        with logged_in_client.session_transaction() as session:
            assert session["_flashes"][-1][0] == "danger"
    else:
        assert response.location == "/account"
        assert row == {
            "title": "Changed title",
            "file_url": "https://files.example.test/replacement.zip",
            "file_hash": digest,
        }


@pytest.mark.parametrize(("url", "valid"), [
    ("javascript:alert(1)//ko-fi.com", False),
    ("https://evil.com/?ko-fi.com", False),
    ("https://ko-fi.com.evil.com", False),
    ("https://evil.com\\@ko-fi.com/name", False),
    ("http://ko-fi.com/name", False),
    ("https://ko-fi.com/name", True),
    ("https://www.patreon.com/name", True),
])
def test_support_link_requires_https_and_allowed_host(app_module, url, valid):
    assert importlib.import_module("leafmods.utils").is_valid_support_link(url) is valid


@pytest.mark.parametrize(("target", "expected"), [
    ("https://external.example/path", "/"),
    ("//external.example/path", "/"),
    ("/\\external.example/path", "/"),
    ("/\t/external.example/path", "/"),
    ("/bookmarks", "/bookmarks"),
])
def test_login_redirect_stays_local(client, password, target, expected):
    response = client.post("/login", data={
        "email": "tester", "password": password, "next": target,
    })
    assert response.status_code == 302
    assert response.location == expected


@pytest.mark.parametrize("email", ["tester@example.test", "new@example.test"])
def test_google_login_rejects_unverified_email(client, app_module, monkeypatch, db, email):
    google = Mock(authorized=True)
    google.get.return_value = Mock(ok=True, **{
        "json.return_value": {"email": email, "verified_email": False},
    })
    monkeypatch.setattr(importlib.import_module("leafmods.blueprints.oauth"), "google", google)
    before = db("SELECT id, email, email_verified FROM users ORDER BY id")
    response = client.get("/google_login")
    assert response.status_code == 302
    assert response.location == "/login"
    with client.session_transaction() as session:
        assert "_user_id" not in session
        assert ("danger", "Google has not verified your email address.") in session["_flashes"]
    assert db("SELECT id, email, email_verified FROM users ORDER BY id") == before


@pytest.mark.parametrize(("variable", "value"), [
    ("SECRET_KEY", None),
    ("SECRET_KEY", "dev_secret_change_me"),
    ("ANALYTICS_SALT", None),
    ("ANALYTICS_SALT", "CHANGE_ME_SALT"),
    (None, None),
])
def test_production_secrets_on_fresh_import(variable, value):
    env = dict(os.environ, APP_ENV="production", SECRET_KEY="test-production-key",
               ANALYTICS_SALT="test-production-salt")
    if variable is not None:
        if value is None:
            env.pop(variable)
        else:
            env[variable] = value
    result = subprocess.run(
        [sys.executable, "-B", "-c", "import dotenv; dotenv.load_dotenv = lambda *a: None; import app"],
        cwd=Path(__file__).resolve().parents[1], env=env, capture_output=True, text=True, timeout=15,
    )
    if variable is None:
        assert result.returncode == 0, result.stderr
    else:
        assert result.returncode != 0
        assert f"RuntimeError: Set {variable}" in result.stderr


@pytest.mark.parametrize("path", ["/login", "/register", "/forgot-password", "/reset-password", "/resend-pending"])
def test_auth_post_requires_csrf(client, app_module, monkeypatch, path):
    monkeypatch.setitem(app_module.app.config, "WTF_CSRF_ENABLED", True)
    response = client.post(path)
    assert response.status_code == 303
    with client.session_transaction() as session:
        assert ("danger", "Security check failed (CSRF). Refresh and try again.") in session["_flashes"]


def test_login_accepts_csrf_token_from_form(client, app_module, monkeypatch, password):
    monkeypatch.setitem(app_module.app.config, "WTF_CSRF_ENABLED", True)
    page = client.get("/login")
    login_form = page.text.split('id="login-form"', 1)[1].split("</form>", 1)[0]
    token = re.search(r'name="csrf_token" value="([^"]+)"', login_form)
    assert token
    response = client.post("/login", data={
        "email": "tester", "password": password, "csrf_token": token.group(1),
    })
    assert response.status_code == 302
    with client.session_transaction() as session:
        assert session["_user_id"] == "1"


def test_search_hides_internal_errors(client, monkeypatch, caplog):
    from leafmods import db

    monkeypatch.setattr(db, "get_db_connection", Mock(side_effect=RuntimeError("internal database detail")))
    response = client.get("/search?q=mod")
    assert response.status_code == 500
    assert response.get_json() == {"error": "Search failed"}
    assert "internal database detail" in caplog.text
