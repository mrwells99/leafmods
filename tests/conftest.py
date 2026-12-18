import importlib
import sys
from pathlib import Path
from unittest.mock import Mock

import mysql.connector
import pytest
from flask_bcrypt import Bcrypt


ROOT = Path(__file__).resolve().parents[1]
TEST_ENV = {
    "APP_ENV": "dev",
    "RECAPTCHA_ENABLED": "0",
    "SECRET_KEY": "test",
    "DB_HOST": "127.0.0.1",
    "DB_PORT": "3307",
    "DB_USER": "leafmods",
    "DB_PASS": "leafmods",
    "DB_NAME": "leafmods_test",
}


@pytest.fixture(scope="session")
def app_module():
    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(str(ROOT))
        # The repo tracks app.cpython-312.pyc. Leave it untouched on test runs.
        patch.setattr(sys, "dont_write_bytecode", True)
        for key, value in TEST_ENV.items():
            patch.setenv(key, value)
        yield importlib.import_module("app")


@pytest.fixture(scope="session")
def database(app_module, password):
    with mysql.connector.connect(
        host=TEST_ENV["DB_HOST"], port=int(TEST_ENV["DB_PORT"]),
        user="root", password="rootpw",
    ) as connection, connection.cursor() as cursor:
        cursor.execute("DROP DATABASE IF EXISTS leafmods_test")
        cursor.execute("CREATE DATABASE leafmods_test CHARACTER SET utf8mb4")
        cursor.execute("GRANT ALL ON leafmods_test.* TO 'leafmods'@'%'")
        cursor.execute("USE leafmods_test")
        cursor.execute((ROOT / "schema.sql").read_text(encoding="utf-8"))
        while cursor.nextset():
            pass

    connect = importlib.import_module("db").get_db_connection
    password_hash = Bcrypt().generate_password_hash(password, rounds=4).decode("utf-8")
    return connect, password_hash


@pytest.fixture(scope="session")
def password():
    return "TestPassword123!"


@pytest.fixture
def db(database):
    connect, password_hash = database
    with connect() as connection, connection.cursor() as cursor:
        # Cascades clear dependent rows. Anonymous analytics and pending signups
        # have no parent row to delete.
        cursor.execute("DELETE FROM analytics_events")
        cursor.execute("DELETE FROM pending_registrations")
        cursor.execute("DELETE FROM users")
        cursor.execute("DELETE FROM games")
        cursor.executemany(
            "INSERT INTO games (id, name) VALUES (%s, %s)",
            [(1, "Example Game"), (2, "Other Game")],
        )
        cursor.executemany(
            """
            INSERT INTO users
                (id, username, email, password_hash, is_admin, is_banned, email_verified)
            VALUES (%s, %s, %s, %s, %s, %s, TRUE)
            """,
            [
                (1, "tester", "tester@example.test", password_hash, False, False),
                (2, "testadmin", "admin@example.test", password_hash, True, False),
                (3, "banneduser", "banned@example.test", password_hash, False, True),
            ],
        )
        cursor.executemany(
            """
            INSERT INTO mods (id, title, uploader_id, game_id, file_url, description)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            [
                (1, "Example Mod", 1, 1, "https://files.example.test/first.zip", "First mod"),
                (2, "Other Mod", 2, 2, "https://files.example.test/second.zip", "Second mod"),
            ],
        )
        cursor.execute(
            "INSERT INTO mod_comments (id, mod_id, user_id, comment) VALUES (1, 1, 2, 'Nice work!')"
        )
        connection.commit()

    def query(sql, params=()):
        with connect() as connection, connection.cursor(dictionary=True) as cursor:
            cursor.execute(sql, params)
            return cursor.fetchall()

    return query


@pytest.fixture
def email_mock(app_module, monkeypatch):
    send_email = Mock(return_value=True)
    monkeypatch.setattr(importlib.import_module("leafmods.services.email"), "send_email", send_email)
    return send_email


@pytest.fixture
def client(app_module, db, email_mock, monkeypatch):
    app = app_module.app
    monkeypatch.setitem(app.config, "TESTING", True)
    monkeypatch.setitem(app.config, "WTF_CSRF_ENABLED", False)
    monkeypatch.setattr(importlib.import_module("leafmods.extensions").limiter, "enabled", False)
    monkeypatch.setattr(importlib.import_module("leafmods.services.storage"), "upload_to_b2", lambda path, name: f"https://files.example.test/{name}")
    monkeypatch.setattr(importlib.import_module("leafmods.services.scanning"), "clam_scan", lambda *args, **kwargs: (True, None))
    monkeypatch.setattr(
        importlib.import_module("leafmods.services.images"), "save_web_images",
        lambda file, name: (
            f"https://files.example.test/{name}_800.webp",
            f"https://files.example.test/{name}_400.webp",
        ),
    )
    monkeypatch.setattr(importlib.import_module("leafmods.services.captcha"), "verify_recaptcha", lambda: True)
    return app.test_client()


@pytest.fixture
def logged_in_client(client, password):
    response = client.post("/login", data={"email": "tester", "password": password})
    assert response.status_code == 302
    with client.session_transaction() as session:
        assert session["_user_id"] == "1"
    return client


@pytest.fixture
def admin_client(client, password):
    response = client.post("/login", data={"email": "testadmin", "password": password})
    assert response.status_code == 302
    with client.session_transaction() as session:
        assert session["_user_id"] == "2"
    return client
