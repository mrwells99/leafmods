from leafmods.extensions import limiter
from leafmods.models import User
from leafmods.services import email
from leafmods.services.email import BASE_URL, SITE_NAME, make_verification_token, send_verification_email_pending
from leafmods.utils import mask_email, ensure_unique_username
from flask import Blueprint
from flask import render_template, render_template_string, request, redirect, url_for, session, flash
from flask_login import login_user, login_required, current_user
import re
import hashlib
import datetime as dt
from jinja2 import TemplateNotFound


bp = Blueprint("verify", __name__)


@bp.route("/verify-sent")
def verify_sent():
    email = request.args.get("email")
    masked = mask_email(email) if email else None
    try:
        return render_template("verify_sent.html", email=email, masked=masked)
    except TemplateNotFound:
        # minimal fallback so you don't 500 if template isn't there yet
        return render_template_string(
            """
            <main style="font-family: system-ui; max-width: 640px; margin: 3rem auto;">
              <h2>Check your email</h2>
              {% if email %}
                <p>We sent a verification link to <b>{{ masked }}</b>.</p>
              {% else %}
                <p>We sent you a verification link.</p>
              {% endif %}
              <form method="post" action="{{ url_for('verify.resend_pending') }}">
                <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                <input type="email" name="email" placeholder="you@example.com" required style="padding:8px;width:70%">
                <button style="padding:8px 14px;">Resend email</button>
              </form>
            </main>
            """,
            email=email,
            masked=masked,
        )

@bp.route("/resend-pending", methods=["POST"])
@limiter.limit("3 per hour")
def resend_pending():
    from db import get_db_connection
    email = (request.form.get("email") or "").strip().lower()
    if not re.match(r"^[^@]+@[^@]+\.[^@]+$", email):
        flash("Enter a valid email.", "danger")
        return redirect(url_for("verify.verify_sent"))
    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    # cleanup expired first
    cur.execute("DELETE FROM pending_registrations WHERE expires_at < UTC_TIMESTAMP()")

    cur.execute("SELECT * FROM pending_registrations WHERE email=%s", (email,))
    pending = cur.fetchone()
    if not pending:
        conn.close()
        flash("No pending signup found for that email. Register again.", "warning")
        return redirect(url_for("auth.register"))

    # simple per-email throttle: require 5 minutes between sends
    last_sent = pending.get("sent_at")
    if last_sent and (dt.datetime.utcnow() - last_sent).total_seconds() < 300:
        conn.close()
        flash("Please wait a few minutes before requesting another email.")
        return redirect(url_for("verify.verify_sent", email=email))

    conn.close()
    send_verification_email_pending(pending)
    flash("Verification email sent.")
    return redirect(url_for("verify.verify_sent", email=email))

@bp.route("/verify-pending")
def verify_pending():
    from db import get_db_connection
    pid = request.args.get("pid", type=int)
    raw = request.args.get("token", type=str)
    if not pid or not raw:
        flash("Invalid verification link.")
        return redirect(url_for("auth.login"))

    token_hash = hashlib.sha256(raw.encode()).hexdigest()
    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT * FROM pending_registrations WHERE id=%s", (pid,))
    pending = cur.fetchone()
    if not pending or not pending.get("token_hash"):
        conn.close()
        flash("Invalid or already used verification link.")
        return redirect(url_for("auth.login"))

    if pending["token_hash"] != token_hash:
        conn.close()
        flash("Invalid verification token.")
        return redirect(url_for("auth.login"))

    if pending.get("expires_at") and dt.datetime.utcnow() > pending["expires_at"]:
        conn.close()
        flash("Verification link has expired. Please resend a new one.")
        return redirect(url_for("verify.verify_sent", email=pending["email"]))

    # create the real user now
    # if username got taken since pending, pick a variant
    username = pending["username"]
    cur.execute("SELECT 1 FROM users WHERE username=%s", (username,))
    if cur.fetchone():
        username = ensure_unique_username(username)

    cur.execute("SELECT 1 FROM users WHERE email=%s", (pending["email"],))
    if cur.fetchone():
        # user got created in the meantime; treat as success and just log them in
        cur.execute("DELETE FROM pending_registrations WHERE id=%s", (pid,))
        conn.commit()
        cur.execute("SELECT * FROM users WHERE email=%s", (pending["email"],))
        row = cur.fetchone()
        conn.close()
        login_user(User(row["id"], row["username"], row["email"], row.get("is_admin", 0)))
        session["user"] = row["username"]
        flash("Your email is verified! You’re good to go.")
        return redirect(url_for("account.account"))

    cur.execute(
        """
        INSERT INTO users (username, email, password_hash, email_verified)
        VALUES (%s,%s,%s,1)
        """,
        (username, pending["email"], pending["password_hash"]),
    )

    conn.commit()
    user_id = cur.lastrowid
    # consume pending
    cur.execute("DELETE FROM pending_registrations WHERE id=%s", (pid,))
    conn.commit()
    cur.execute("SELECT id, username, email, is_admin FROM users WHERE id=%s", (user_id,))
    row = cur.fetchone()
    conn.close()

    login_user(User(row["id"], row["username"], row["email"], row.get("is_admin", 0)))
    session["user"] = row["username"]
    flash("Your email is verified! You’re good to go.")
    return redirect(url_for("account.account"))

@bp.route("/resend-verification", methods=["POST"])
@limiter.limit("3 per hour")
@login_required
def resend_verification():
    from db import get_db_connection
    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT * FROM users WHERE id=%s", (current_user.id,))
    user = cur.fetchone()
    if user["email_verified"]:
        conn.close()
        flash("Already verified.")
        return redirect(url_for("account.account"))

    # throttle per-user 5 minutes
    cur.execute("SELECT last_verification_resent_at FROM users WHERE id=%s", (current_user.id,))
    last = cur.fetchone()["last_verification_resent_at"]
    if last and (dt.datetime.utcnow() - last).total_seconds() < 300:
        conn.close()
        flash("Please wait a few minutes before requesting another email.")
        return redirect(url_for("account.account"))

    # generate token on users table (legacy scheme)
    raw, hashed = make_verification_token()
    now = dt.datetime.utcnow()
    expires = now + dt.timedelta(hours=24)
    cur.execute(
        """
        UPDATE users
        SET email_verification_hash=%s,email_verification_sent_at=%s,
            email_verification_expires_at=%s,last_verification_resent_at=%s
        WHERE id=%s
        """,
        (hashed, now, expires, now, current_user.id),
    )
    conn.commit()
    link = f"{BASE_URL}/verify?uid={current_user.id}&token={raw}"
    subject = f"Verify your {SITE_NAME} email"
    html = f"""
    <div style="font-family:system-ui,-apple-system,Segoe UI,Roboto">
      <h2>Verify your email</h2>
      <p>Hi {user['username']}, click the button below to verify your address for {SITE_NAME}.</p>
      <p><a href="{link}" style="background:#10b981;color:#fff;padding:10px 16px;border-radius:8px;text-decoration:none;">Verify email</a></p>
      <p>If the button doesn’t work, paste this URL into your browser:</p>
      <code>{link}</code>
      <p>This link expires in 24 hours.</p>
      <hr><small>Replies go to Admin@leafmods.com</small>
    </div>
    """
    email.send_email(user["email"], subject, html, text_body=f"Verify your email: {link}\n(Expires in 24 hours)")
    conn.close()
    flash("Verification email sent.")
    return redirect(url_for("account.account"))

@bp.route("/verify")
def verify_legacy_user_flow():
    from db import get_db_connection
    uid = request.args.get("uid", type=int)
    raw = request.args.get("token", type=str)
    if not uid or not raw:
        flash("Invalid verification link.")
        return redirect(url_for("auth.login"))

    token_hash = hashlib.sha256(raw.encode()).hexdigest()
    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        "SELECT id,email_verified,email_verification_hash,email_verification_expires_at FROM users WHERE id=%s",
        (uid,),
    )
    user = cur.fetchone()
    if not user or not user["email_verification_hash"]:
        conn.close()
        flash("Invalid or already used verification link.")
        return redirect(url_for("auth.login"))

    if user["email_verification_hash"] != token_hash:
        conn.close()
        flash("Invalid verification token.")
        return redirect(url_for("auth.login"))

    if user["email_verification_expires_at"] and dt.datetime.utcnow() > user["email_verification_expires_at"]:
        conn.close()
        flash("Verification link has expired. Please resend a new one.")
        return redirect(url_for("account.account"))

    cur.execute(
        """
        UPDATE users
        SET email_verified=1,
            email_verification_hash=NULL,
            email_verification_sent_at=NULL,
            email_verification_expires_at=NULL
        WHERE id=%s
        """,
        (uid,),
    )
    conn.commit()
    conn.close()
    flash("Your email is verified! You’re good to go.")
    return redirect(url_for("account.account"))
