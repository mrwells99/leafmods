from leafmods.extensions import bcrypt
from leafmods.models import User
from leafmods.utils import slugify, ensure_unique_username
from flask_dance.contrib.google import make_google_blueprint, google
from flask_dance.contrib.github import make_github_blueprint, github
from flask import Blueprint
from flask import redirect, url_for, session, flash
from flask_login import login_user
import os
import secrets


bp = Blueprint("oauth", __name__)


@bp.route('/google_login')
def google_login():
    from db import get_db_connection
    if not google.authorized:
        flash("Google auth failed.")
        return redirect(url_for("auth.login"))
    resp = google.get("/oauth2/v2/userinfo")
    if not resp.ok:
        flash("Could not fetch Google profile.")
        return redirect(url_for("auth.login"))
    data = resp.json()
    email = (data.get("email") or "").lower()
    name_guess = (data.get("given_name") or data.get("name") or email.split("@")[0] or "user")
    if not email:
        flash("Google account has no email.")
        return redirect(url_for("auth.login"))

    if data.get("verified_email") is not True:
        flash("Google has not verified your email address.", "danger")
        return redirect(url_for("auth.login"))

    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT * FROM users WHERE email=%s", (email,))
    user = cur.fetchone()
    if not user:
        username = ensure_unique_username(slugify(name_guess) or "user")
        pw_hash = bcrypt.generate_password_hash(secrets.token_urlsafe(16)).decode("utf-8")
        cur.execute(
            "INSERT INTO users (username,email,password_hash,email_verified) VALUES (%s,%s,%s,%s)",
            (username, email, pw_hash, 1),
        )
        conn.commit()
        cur.execute("SELECT * FROM users WHERE email=%s", (email,))
        user = cur.fetchone()
    conn.close()

    login_user(User(user["id"], user["username"], user["email"], user.get("is_admin", 0)))
    session["user"] = user["username"]
    return redirect(url_for("account.account"))

@bp.route('/github_login')
def github_login():
    from db import get_db_connection
    if not github.authorized:
        flash("GitHub auth failed.")
        return redirect(url_for("auth.login"))

    # Find primary + verified email
    emails_resp = github.get("/user/emails")
    if not emails_resp.ok:
        flash("Could not fetch GitHub emails.")
        return redirect(url_for("auth.login"))
    emails = emails_resp.json() or []
    primary_verified = next((e for e in emails if e.get("primary") and e.get("verified")), None)
    if not primary_verified:
        flash("Your GitHub account needs a primary verified email to sign in here. Please verify on GitHub.", "warning")
        return redirect(url_for("auth.login"))
    email = primary_verified["email"].lower()

    user_resp = github.get("/user")
    gh = user_resp.json() if user_resp.ok else {}
    name_guess = gh.get("name") or gh.get("login") or email.split("@")[0]

    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT * FROM users WHERE email=%s", (email,))
    user = cur.fetchone()
    if not user:
        username = ensure_unique_username(slugify(name_guess) or "user")
        pw_hash = bcrypt.generate_password_hash(secrets.token_urlsafe(16)).decode("utf-8")
        cur.execute(
            "INSERT INTO users (username,email,password_hash,email_verified) VALUES (%s,%s,%s,%s)",
            (username, email, pw_hash, 1),
        )
        conn.commit()
        cur.execute("SELECT * FROM users WHERE email=%s", (email,))
        user = cur.fetchone()
    conn.close()

    login_user(User(user["id"], user["username"], user["email"], user.get("is_admin", 0)))
    session["user"] = user["username"]
    return redirect(url_for("account.account"))

def register_oauth(app):
    google_bp = make_google_blueprint(
        client_id=os.getenv("GOOGLE_CLIENT_ID"),
        client_secret=os.getenv("GOOGLE_CLIENT_SECRET"),
        redirect_to="oauth.google_login",
    )
    app.register_blueprint(google_bp, url_prefix="/login")

    github_bp = make_github_blueprint(
        client_id=os.getenv("GITHUB_CLIENT_ID"),
        client_secret=os.getenv("GITHUB_CLIENT_SECRET"),
        redirect_to="oauth.github_login",
    )
    app.register_blueprint(github_bp, url_prefix="/login")
