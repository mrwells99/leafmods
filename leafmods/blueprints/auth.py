from leafmods.extensions import bcrypt, limiter
from leafmods.models import User
from leafmods.services import email as email_service, captcha
from leafmods.services.email import BASE_URL, SITE_NAME, make_verification_token, send_verification_email_pending
from leafmods.services.analytics import track
from leafmods.utils import is_strong_password
from flask import Blueprint
from flask import render_template, request, redirect, url_for, session, flash
from flask_login import login_user, login_required, logout_user, current_user
import os
import re
import hashlib
import datetime as dt
from flask import current_app


bp = Blueprint("auth", __name__)


@bp.route('/login', methods=['GET', 'POST'])
@limiter.limit("10 per minute", methods=["POST"])
def login():
    from db import get_db_connection

    next_page = request.form.get("next") or request.args.get("next") or url_for("mods.home")
    if not next_page.startswith("/") or next_page.startswith(("//", "/\\")) or re.search(r"[\x00-\x1f\x7f]", next_page):
        next_page = url_for("mods.home")
    error = None

    if request.method == "POST":
        # ✅ Only verify on POST
        if not captcha.verify_recaptcha():  # auto-extracts token or bypasses if disabled
            error = "reCAPTCHA verification failed. Try again."
            return render_template("login.html", error=error), 429

        email_or_username = (request.form.get("email") or "").strip()
        password = request.form.get("password") or ""

        # auth
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            "SELECT * FROM users WHERE email = %s OR username = %s",
            (email_or_username, email_or_username),
        )
        user = cursor.fetchone()
        cursor.close(); conn.close()

        if user and user.get("is_banned"):
            flash("This account has been banned.", "danger")
            return redirect(url_for("auth.login"))

        if user and bcrypt.check_password_hash(user["password_hash"], password):
            login_user(User(user["id"], user["username"], user["email"], user.get("is_admin", 0)))
            session["user"] = user["username"]
            session.modified = True
            try:
                track("login", user_id=user["id"])
            except Exception:
                current_app.logger.exception("track(login) failed")
            return redirect(next_page)

        error = "Invalid email or password."

    # GET or POST fall-through
    return render_template("login.html", error=error)

@bp.route('/register', methods=['GET', 'POST'])
@limiter.limit("10 per minute", methods=["POST"])
def register():
    from db import get_db_connection
    import logging, traceback
    from mysql.connector import IntegrityError

    current_app.logger.setLevel(logging.DEBUG)

    if request.method == "GET":
        current_app.logger.debug("GET /register UA=%s", request.headers.get("User-Agent"))
        return render_template("login.html")

    try:
        # ✅ Only verify on POST
        if not captcha.verify_recaptcha():  # auto-extracts token or bypasses if disabled
            flash("reCAPTCHA verification failed. Try again.", "danger")
            return redirect(url_for("auth.register"))

        username = (request.form.get("username") or "").strip()
        email    = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        confirm  = request.form.get("confirm_password") or ""

        # ---- Validation
        if len(username) < 6:
            flash("Username must be at least 6 characters long.", "danger"); return redirect(url_for("auth.register"))
        if not re.match(r"^[a-zA-Z0-9_]+$", username):
            flash("Username can only contain letters, numbers, and underscores.", "danger"); return redirect(url_for("auth.register"))
        banned_usernames = [
            "admin","moderator","staff","support","system","owner","leafmods","kushmods",
            "fuck","shit","bitch","nigg","cunt","modmail","report","official","nazi",
            "hitler","porn","xxx","sex","root","superuser","webmaster","team","slave"
        ]
        if any(b in username.lower() for b in banned_usernames):
            flash("Username contains restricted words. Try something else.", "danger"); return redirect(url_for("auth.register"))
        if password != confirm:
            flash("Passwords do not match.", "danger"); return redirect(url_for("auth.register"))
        if not re.match(r"^[^@]+@[^@]+\.[^@]+$", email):
            flash("Please enter a valid email address.", "danger"); return redirect(url_for("auth.register"))
        if not is_strong_password(password):
            flash("Password must be at least 8 chars, include an uppercase, a number, and a symbol.", "danger"); return redirect(url_for("auth.register"))

        # ---- DB checks (users + pending)
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        current_app.logger.debug("DB connected")

        cursor.execute(
            "DELETE FROM pending_registrations WHERE expires_at IS NOT NULL AND expires_at < UTC_TIMESTAMP()"
        )

        cursor.execute(
            "SELECT 1 FROM users WHERE (email=%s OR username=%s) AND is_banned=1",
            (email, username),
        )
        if cursor.fetchone():
            cursor.close(); conn.close()
            flash("This email or username is banned and cannot be used.", "danger")
            return redirect(url_for("auth.register"))

        cursor.execute("SELECT 1 FROM users WHERE username=%s", (username,))
        if cursor.fetchone():
            cursor.close(); conn.close()
            flash("Username already taken.", "danger")
            return redirect(url_for("auth.register"))

        cursor.execute("SELECT 1 FROM users WHERE email=%s", (email,))
        if cursor.fetchone():
            cursor.close(); conn.close()
            flash("Email already registered.", "danger")
            return redirect(url_for("auth.register"))

        cursor.execute("SELECT * FROM pending_registrations WHERE email=%s", (email,))
        pending_by_email = cursor.fetchone()

        cursor.execute("SELECT * FROM pending_registrations WHERE username=%s", (username,))
        pending_by_username = cursor.fetchone()

        if pending_by_username and (not pending_by_email or pending_by_username["id"] != pending_by_email.get("id")):
            if pending_by_username["email"].lower() != email:
                cursor.close(); conn.close()
                flash("Username already taken.", "danger")
                return redirect(url_for("auth.register"))

        pw_hash = bcrypt.generate_password_hash(password).decode("utf-8")

        try:
            if pending_by_email:
                cursor.execute(
                    """
                    UPDATE pending_registrations
                       SET username=%s,
                           password_hash=%s,
                           token_hash='',
                           sent_at=UTC_TIMESTAMP(),
                           expires_at=UTC_TIMESTAMP()
                     WHERE id=%s
                    """,
                    (username, pw_hash, pending_by_email["id"]),
                )
                conn.commit()
                pending_id = pending_by_email["id"]
            elif pending_by_username:
                cursor.execute(
                    """
                    UPDATE pending_registrations
                       SET email=%s,
                           password_hash=%s,
                           token_hash='',
                           sent_at=UTC_TIMESTAMP(),
                           expires_at=UTC_TIMESTAMP()
                     WHERE id=%s
                    """,
                    (email, pw_hash, pending_by_username["id"]),
                )
                conn.commit()
                pending_id = pending_by_username["id"]
            else:
                cursor.execute(
                    """
                    INSERT INTO pending_registrations
                        (email, username, password_hash, token_hash, sent_at, expires_at)
                    VALUES
                        (%s,    %s,       %s,            %s,         UTC_TIMESTAMP(), UTC_TIMESTAMP())
                    """,
                    (email, username, pw_hash, ""),
                )
                conn.commit()
                pending_id = cursor.lastrowid

        except IntegrityError as e:
            current_app.logger.warning("IntegrityError during pending upsert: %s", e)
            cursor.execute("SELECT email FROM pending_registrations WHERE username=%s", (username,))
            row_u = cursor.fetchone()
            if row_u and row_u["email"].lower() != email:
                cursor.close(); conn.close()
                flash("Username already taken.", "danger")
                return redirect(url_for("auth.register"))

            cursor.execute("SELECT username FROM pending_registrations WHERE email=%s", (email,))
            row_e = cursor.fetchone()
            if row_e and row_e["username"].lower() != username.lower():
                cursor.close(); conn.close()
                flash("This email is already pending with a different username. Use that username or wait a minute and try again.", "danger")
                return redirect(url_for("auth.register"))

            cursor.execute("SELECT id FROM pending_registrations WHERE email=%s", (email,))
            row = cursor.fetchone()
            pending_id = row["id"] if row else None

        cursor.execute("SELECT * FROM pending_registrations WHERE id=%s", (pending_id,))
        pending_row = cursor.fetchone()
        cursor.close(); conn.close()

        ok = send_verification_email_pending(pending_row)
        if not ok:
            flash("We saved your sign-up, but couldn’t send the email right now. Use ‘Resend email’ in a few minutes.", "warning")

        return redirect(url_for("verify.verify_sent", email=email))

    except Exception:
        current_app.logger.error("REGISTER 500:\n%s", traceback.format_exc())
        flash("Something went wrong while creating your account. Please try again.", "danger")
        return render_template("login.html"), 500

@bp.route('/logout')
@login_required
def logout():
    session.pop("user", None)
    logout_user()
    return redirect(url_for("mods.home"))

@bp.route('/forgot-password', methods=['GET', 'POST'])
@limiter.limit("5 per hour")
def forgot_password():
    from db import get_db_connection
    """Password reset request - for logged-out users"""
    if request.method == "GET":
        return render_template("forgot_password.html")
    
    email = (request.form.get("email") or "").strip().lower()
    
    if not re.match(r"^[^@]+@[^@]+\.[^@]+$", email):
        flash("Please enter a valid email address.", "danger")
        return redirect(url_for("auth.forgot_password"))
    
    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT id, username, email FROM users WHERE email=%s", (email,))
    user = cur.fetchone()
    
    # Always show success message to prevent email enumeration
    success_msg = "If that email exists in our system, we've sent you a password reset link."
    
    if user:
        # Generate reset token using your existing function
        raw_token, token_hash = make_verification_token()
        expires = dt.datetime.utcnow() + dt.timedelta(hours=2)
        
        cur.execute(
            "UPDATE users SET password_reset_hash=%s, password_reset_expires=%s WHERE id=%s",
            (token_hash, expires, user["id"])
        )
        conn.commit()
        
        # Send reset email using your existing Mailjet function
        reset_link = f"{BASE_URL}/reset-password?uid={user['id']}&token={raw_token}"
        subject = f"Reset your {SITE_NAME} password"
        html_body = f"""
        <div style="font-family:system-ui,-apple-system,Segoe UI,Roboto">
            <h2>Reset your password</h2>
            <p>Hi {user['username']},</p>
            <p>You requested a password reset for your {SITE_NAME} account. Click the button below:</p>
            <p><a href="{reset_link}" style="background:#dc2626;color:#fff;padding:12px 20px;border-radius:8px;text-decoration:none;display:inline-block;">Reset Password</a></p>
            <p>Or copy this link: <code>{reset_link}</code></p>
            <p><strong>This link expires in 2 hours.</strong></p>
            <p>If you didn't request this, ignore this email.</p>
            <hr><small>Replies go to Admin@leafmods.com</small>
        </div>
        """
        
        email_service.send_email(user["email"], subject, html_body, f"Reset: {reset_link}")
        current_app.logger.info(f"Password reset sent to {email}")
    
    conn.close()
    flash(success_msg, "success")
    return redirect(url_for("auth.forgot_password"))

@bp.route('/reset-password', methods=['GET', 'POST'])
def reset_password():
    from db import get_db_connection
    """Handle password reset with token"""
    uid = request.args.get("uid", type=int)
    token = request.args.get("token", type=str)
    
    if not uid or not token:
        flash("Invalid password reset link.", "danger")
        return redirect(url_for("auth.login"))
    
    # Verify token
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    
    cur.execute(
        "SELECT id, username, email, password_reset_hash, password_reset_expires FROM users WHERE id=%s", 
        (uid,)
    )
    user = cur.fetchone()
    
    if not user or not user.get("password_reset_hash"):
        conn.close()
        flash("Invalid or expired password reset link.", "danger")
        return redirect(url_for("auth.login"))
    
    if user["password_reset_hash"] != token_hash:
        conn.close()
        flash("Invalid password reset token.", "danger")
        return redirect(url_for("auth.login"))
    
    if user.get("password_reset_expires") and dt.datetime.utcnow() > user["password_reset_expires"]:
        conn.close()
        flash("Password reset link has expired.", "danger")
        return redirect(url_for("auth.forgot_password"))
    
    if request.method == "GET":
        conn.close()
        return render_template("reset_password.html", user=user)
    
    # POST: Process password reset
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")
    
    if new_password != confirm_password:
        conn.close()
        flash("Passwords do not match.", "danger")
        return render_template("reset_password.html", user=user)
    
    if not is_strong_password(new_password):
        conn.close()
        flash("Password must be at least 8 chars, include uppercase, number & symbol.", "danger")
        return render_template("reset_password.html", user=user)
    
    # Update password and clear reset token
    new_hash = bcrypt.generate_password_hash(new_password).decode("utf-8")
    cur.execute(
        "UPDATE users SET password_hash=%s, password_reset_hash=NULL, password_reset_expires=NULL WHERE id=%s",
        (new_hash, uid)
    )
    conn.commit()
    conn.close()
    
    flash("Your password has been reset successfully! You can now log in.", "success")
    return redirect(url_for("auth.login"))

@bp.route('/change-password', methods=['GET', 'POST'])
@login_required
def change_password():
    from db import get_db_connection
    """Send password reset email to logged-in user (same secure flow)"""
    if request.method == "GET":
        return render_template("change_password_request.html")
    
    # Generate reset token for current user
    raw_token, token_hash = make_verification_token()
    expires = dt.datetime.utcnow() + dt.timedelta(hours=2)
    
    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT email, username FROM users WHERE id=%s", (current_user.id,))
    user = cur.fetchone()
    
    cur.execute(
        "UPDATE users SET password_reset_hash=%s, password_reset_expires=%s WHERE id=%s",
        (token_hash, expires, current_user.id)
    )
    conn.commit()
    conn.close()
    
    # Send email
    reset_link = f"{BASE_URL}/reset-password?uid={current_user.id}&token={raw_token}"
    subject = f"Change your {SITE_NAME} password"
    html_body = f"""
    <div style="font-family:system-ui,-apple-system,Segoe UI,Roboto">
        <h2>Change your password</h2>
        <p>Hi {user['username']},</p>
        <p>You requested to change your password. Click below:</p>
        <p><a href="{reset_link}" style="background:#00ff00;color:#000;padding:12px 20px;border-radius:8px;text-decoration:none;">Change Password</a></p>
        <p>Or copy: <code>{reset_link}</code></p>
        <p><strong>Link expires in 2 hours.</strong></p>
        <hr><small>Replies go to Admin@leafmods.com</small>
    </div>
    """
    
    # Add debug logging
    current_app.logger.info(f"MAILJET_API_KEY present: {bool(os.getenv('MAILJET_API_KEY'))}")
    current_app.logger.info(f"BASE_URL: {BASE_URL}")
    
    send_success = email_service.send_email(user["email"], subject, html_body, f"Change password: {reset_link}")
    current_app.logger.info(f"Email send attempt - Success: {send_success}")
    
    if send_success:
        flash("We've sent you an email with a link to change your password.", "success")
    else:
        flash("Error sending email. Try again later.", "danger")
    
    return redirect(url_for("account.account"))
