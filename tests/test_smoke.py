import importlib
import json
import re
from io import BytesIO
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

import pytest


JSON_HEADERS = {"Accept": "application/json"}
BROWSER_HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Firefox/128.0"}


@pytest.mark.parametrize(
    "path",
    [
        "/", "/mods/1", "/mod/1", "/mods/1/1/download", "/privacy-policy",
        "/login", "/register", "/forgot-password", "/user/tester",
    ],
)
def test_public_page(client, path):
    response = client.get(path)
    assert response.status_code == 200
    assert response.mimetype == "text/html"


def test_search_returns_json(client):
    response = client.get("/search?q=x")
    assert response.status_code == 200
    results = response.get_json()
    assert [game["id"] for game in results["games"]] == [1]
    assert [mod["id"] for mod in results["mods"]] == [1]
    assert results["mods"][0]["uploader_username"] == "tester"


@pytest.mark.parametrize(
    "path", ["/mods/999", "/mod/999", "/mods/1/999/download", "/mods/2/1/download", "/download/999"],
)
def test_unknown_game_or_mod(client, path):
    assert client.get(path, headers=BROWSER_HEADERS).status_code == 404


def test_login_sets_session(client, password):
    response = client.post("/login", data={"email": "tester@example.test", "password": password})
    assert response.status_code == 302
    assert response.location == "/"
    with client.session_transaction() as session:
        assert session["_user_id"] == "1"
        assert session["user"] == "tester"


def test_wrong_password_shows_error(client):
    response = client.post("/login", data={"email": "tester", "password": "wrong-password"})
    assert response.status_code == 200
    assert b"Invalid email or password." in response.data
    with client.session_transaction() as session:
        assert "_user_id" not in session


def test_banned_user_is_refused(client, password):
    response = client.post("/login", data={"email": "banneduser", "password": password})
    assert response.status_code == 302
    assert response.location == "/login"
    with client.session_transaction() as session:
        assert "_user_id" not in session
        assert ("danger", "This account has been banned.") in session["_flashes"]


@pytest.mark.parametrize("path", ["/account", "/bookmarks", "/upload"])
def test_signed_in_page(logged_in_client, path):
    assert logged_in_client.get(path).status_code == 200


@pytest.mark.parametrize("path", ["/account", "/bookmarks", "/upload"])
def test_signed_out_page_redirects_to_login(client, path):
    response = client.get(path)
    assert response.status_code == 302
    location = urlsplit(response.location)
    assert location.path == "/login"
    assert parse_qs(location.query)["next"] == [path]


def test_normal_user_cannot_access_admin(logged_in_client):
    assert logged_in_client.get("/admin").status_code == 403


@pytest.mark.parametrize("path", ["/admin", "/admin/analytics"])
def test_admin_page(admin_client, path):
    assert admin_client.get(path).status_code == 200


def test_admin_analytics_reports_tracked_events(admin_client, db):
    columns = {row["Field"] for row in db("SHOW COLUMNS FROM analytics_events")}
    assert {"type", "ref_host"} <= columns
    assert columns.isdisjoint({"event_type", "referrer"})

    referrer = "https://example.test/mods"
    assert admin_client.get("/mod/1").status_code == 200
    assert admin_client.get("/download/1", headers={
        **BROWSER_HEADERS, "Referer": referrer,
    }).status_code == 302

    dates, = db("SELECT DATE(MIN(ts)) AS start, DATE(MAX(ts)) AS end FROM analytics_events")

    def report(path, **params):
        response = admin_client.get(f"/admin/analytics/{path}", query_string={**dates, **params})
        assert response.status_code == 200
        return response.get_json()

    event, = report("events", event_type="download")
    assert event["event_type"] == "download"
    assert event["referrer"] == referrer
    assert event["mod_id"] == 1

    series, = report("timeseries")
    top_mod, = report("top-mods")
    assert top_mod["mod_id"] == 1
    for row in (report("summary"), series, top_mod):
        assert int(row["views"]) == int(row["downloads"]) == 1
    assert report("referrers") == [{"host": referrer, "downloads": 1}]


def test_register_saves_pending_signup_and_sends_email(client, db, email_mock):
    email = "newplayer@example.test"
    response = client.post("/register", data={
        "username": "newplayer",
        "email": email,
        "password": "Register123!",
        "confirm_password": "Register123!",
    })
    assert response.status_code == 302
    location = urlsplit(response.location)
    assert location.path == "/verify-sent"
    assert parse_qs(location.query)["email"] == [email]
    pending, = db(
        "SELECT username, token_hash, expires_at > UTC_TIMESTAMP() AS active "
        "FROM pending_registrations WHERE email = %s",
        (email,),
    )
    assert pending["username"] == "newplayer"
    assert len(pending["token_hash"]) == 64
    assert pending["active"] == 1
    assert db("SELECT id FROM users WHERE email = %s", (email,)) == []
    email_mock.assert_called_once()
    assert email_mock.call_args.args[0] == email


def upload_zip(client, *, content="LeafMods test mod", **fields):
    archive = BytesIO()
    with ZipFile(archive, "w") as zip_file:
        zip_file.writestr("readme.txt", content)
    archive.seek(0)
    return client.post("/upload", data={
        "mod_name": "Fresh Mod",
        "game_id": "1",
        "description": "Smoke test upload",
        "version": "1.0",
        "game_version": "2.0",
        "mod_file": (archive, "fresh.zip"),
        **fields,
    })


def test_upload_inserts_mod(logged_in_client, db):
    response = upload_zip(logged_in_client)
    assert response.status_code == 201
    payload = response.get_json()
    assert payload["ok"] is True
    mod_id = payload["mod_id"]
    assert payload["redirect_url"] == f"/mod/{mod_id}"
    row, = db(
        "SELECT title, file_url, uploader_id, game_id, scan_status FROM mods WHERE id = %s",
        (mod_id,),
    )
    assert re.fullmatch(
        r"https://files\.example\.test/example-game/fresh-mod-[0-9a-f]{12}\.zip", row.pop("file_url"),
    )
    assert row == {
        "title": "Fresh Mod",
        "uploader_id": 1,
        "game_id": 1,
        "scan_status": "safe",
    }


def test_upload_storage_keys_are_distinct(logged_in_client, app_module, db, password):
    first = upload_zip(logged_in_client, mod_name="Same Mod")
    other_client = app_module.app.test_client()
    assert other_client.post("/login", data={"email": "testadmin", "password": password}).status_code == 302
    second = upload_zip(other_client, mod_name="same mod!", content="Another archive")
    assert first.status_code == second.status_code == 201
    rows = db("SELECT uploader_id, file_url FROM mods WHERE id IN (%s, %s)", (
        first.get_json()["mod_id"], second.get_json()["mod_id"],
    ))
    assert {row["uploader_id"] for row in rows} == {1, 2}
    assert len({row["file_url"] for row in rows}) == 2


def test_post_comment(logged_in_client, db):
    response = logged_in_client.post(
        "/mod/1/comment", data={"comment": "Great mod!"}, headers=JSON_HEADERS,
    )
    assert response.status_code == 201
    assert response.get_json()["ok"] is True
    assert db(
        "SELECT comment, likes FROM mod_comments WHERE mod_id = 1 AND user_id = 1"
    ) == [{"comment": "Great mod!", "likes": 0}]


@pytest.mark.parametrize(
    ("path", "votes_sql", "count_sql", "column"),
    [
        ("/mod/1/like", "SELECT id FROM mod_votes WHERE mod_id = 1 AND user_id = 1",
         "SELECT upvotes FROM mods WHERE id = 1", "upvotes"),
        ("/comment/1/like", "SELECT id FROM comment_votes WHERE comment_id = 1 AND user_id = 1",
         "SELECT likes FROM mod_comments WHERE id = 1", "likes"),
    ],
)
def test_like_toggles_vote_and_counter(logged_in_client, db, path, votes_sql, count_sql, column):
    for count in (1, 0):
        assert logged_in_client.post(path).status_code == 302
        assert len(db(votes_sql)) == count
        assert db(count_sql) == [{column: count}]


@pytest.mark.parametrize(
    ("path", "bookmark_sql"),
    [
        ("/bookmark_game/1", "SELECT id FROM game_bookmarks WHERE user_id = 1 AND game_id = 1"),
        ("/bookmark_mod/1", "SELECT id FROM mod_bookmarks WHERE user_id = 1 AND mod_id = 1"),
    ],
)
def test_bookmark_toggles(logged_in_client, db, path, bookmark_sql):
    for bookmarked in (True, False):
        response = logged_in_client.post(path, json={})
        assert response.status_code == 200
        assert response.get_json() == {"bookmarked": bookmarked}
        assert bool(db(bookmark_sql)) is bookmarked


def test_browser_download_redirects_and_counts(client, db):
    response = client.get("/download/1", headers=BROWSER_HEADERS)
    assert response.status_code == 302
    assert response.location == "https://files.example.test/first.zip"
    assert db("SELECT downloads FROM mods WHERE id = 1") == [{"downloads": 1}]


def test_curl_download_is_blocked_and_does_not_count(client, db):
    response = client.get("/download/1", headers={"User-Agent": "curl/8.0"})
    assert response.status_code == 403
    assert db("SELECT downloads FROM mods WHERE id = 1") == [{"downloads": 0}]


def test_download_records_analytics(client, db):
    response = client.get("/download/1", headers=BROWSER_HEADERS)
    if response.status_code != 302:
        pytest.fail(f"Download returned {response.status_code} before tracking")
    assert len(db("SELECT id FROM analytics_events WHERE `type` = 'download' AND mod_id = 1")) == 1


def test_view_end_beacon_records_event(admin_client, db):
    response = admin_client.post(
        "/api/analytics/beacon", json={"event": "view_end", "dwell_ms": 50}, headers=BROWSER_HEADERS,
    )
    assert response.status_code == 200
    assert response.get_json() == {"ok": True}
    event, = db(
        "SELECT extra, LENGTH(sid_hash) AS sid_bytes, LENGTH(ua_hash) AS ua_bytes, "
        "LENGTH(ip_hash) AS ip_bytes FROM analytics_events WHERE `type` = 'view_end'"
    )
    assert json.loads(event["extra"]) == {"dwell_ms": 50}
    assert event["sid_bytes"] == event["ua_bytes"] == event["ip_bytes"] == 32
    report = admin_client.get("/admin/analytics/events?event_type=view_end")
    assert report.status_code == 200
    assert [row["event_type"] for row in report.get_json()] == ["view_end"]


def test_view_end_beacon_without_csrf_token(client, app_module, monkeypatch, db):
    monkeypatch.setitem(app_module.app.config, "WTF_CSRF_ENABLED", True)
    response = client.post("/api/analytics/beacon", json={"event": "view_end", "dwell_ms": 50})
    assert response.status_code == 200
    assert len(db("SELECT id FROM analytics_events WHERE `type` = 'view_end'")) == 1


def test_mod_page_records_view(client, db):
    assert client.get("/mod/1").status_code == 200
    assert db("SELECT mod_id, game_id FROM analytics_events WHERE `type` = 'view'") == [
        {"mod_id": 1, "game_id": 1},
    ]


def test_upload_saves_metadata(logged_in_client, db):
    response = upload_zip(logged_in_client, tags="maps", dependencies="base mod")
    if response.status_code != 201:
        pytest.fail(f"Upload returned {response.status_code} before saving metadata")
    assert db(
        "SELECT tags, dependencies FROM mods WHERE id = %s", (response.get_json()["mod_id"],),
    ) == [{"tags": "maps", "dependencies": "base mod"}]


def test_comment_allows_ordinary_words(logged_in_client):
    response = logged_in_client.post(
        "/mod/1/comment", data={"comment": "The document has spicy raccoon analysis."}, headers=JSON_HEADERS,
    )
    assert response.status_code == 201


@pytest.mark.parametrize(
    "comment",
    [
        "This is PORN!",
        "Visit xhttps://example.test",
        "Go to x.t.me/channel",
        # Slur stems must still catch longer variants after the word-boundary change.
        "you are a nigga lol",
        "stop being a faggot",
        "that is so retarded",
    ],
)
def test_comment_rejection_uses_generic_message(logged_in_client, comment):
    response = logged_in_client.post(
        "/mod/1/comment", data={"comment": comment}, headers=JSON_HEADERS,
    )
    assert response.status_code == 400
    assert response.get_json() == {"ok": False, "error": "Comment contains restricted content."}


@pytest.mark.parametrize("comment", ["test<SCRIPT prompt", "testONERROR=alert", "test.onion/path"])
def test_comment_filter_blocks_embedded_patterns(app_module, comment):
    assert importlib.import_module("leafmods.services.moderation").is_comment_clean(comment) == (False, "Comment contains restricted content.")
