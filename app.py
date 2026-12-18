from flask import (
    Flask, render_template, render_template_string, request, redirect, url_for,
    session, flash, jsonify, abort, send_from_directory, Blueprint
)
from flask_login import (
    LoginManager, UserMixin, login_user, login_required,
    logout_user, current_user
)
from flask_bcrypt import Bcrypt
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.utils import secure_filename
from dotenv import load_dotenv
from b2sdk.v2 import InMemoryAccountInfo, B2Api
from PIL import Image, ImageOps
import requests
import os
import time
import re
import zipfile
import zlib
import tempfile
import subprocess
import bleach
import logging
import hashlib
import unicodedata
import traceback
import secrets
import ssl
import smtplib
import datetime as dt
from email.message import EmailMessage
from pathlib import Path
from flask_wtf.csrf import CSRFProtect
from jinja2 import TemplateNotFound
from flask_wtf.csrf import CSRFError
from flask import current_app
import logging, smtplib, ssl
import hashlib, json, os, re
from datetime import datetime
from urllib.parse import urlparse
from flask import request, current_app
from flask import Blueprint, request, jsonify
from mysql.connector.errors import Error as MySQLError
BASE_DIR = os.path.abspath(os.path.dirname(__file__)) if "__file__" in globals() else os.getcwd()

server_env = "/etc/leafmods.env"
local_env = os.path.join(BASE_DIR, ".env")

if os.path.exists(server_env):
    load_dotenv(server_env)
else:
    load_dotenv(local_env)

from autofastdl import bp as autofastdl_bp
from admin.analytics_bp import analytics_bp
from routes.analytics_beacon import beacon_bp
from config import DevelopmentConfig, StagingConfig, ProductionConfig

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# REPLACE it with this:
app = Flask(
    __name__,
    template_folder=os.path.join(BASE_DIR, "templates"),
    static_folder=os.path.join(BASE_DIR, "static"),
)
app.secret_key = os.getenv("SECRET_KEY", "dev_secret_change_me")
env = os.getenv("APP_ENV", "production").lower()
if env == "production" and app.secret_key in (None, "", "dev_secret_change_me"):
    raise RuntimeError("Set SECRET_KEY before starting LeafMods in production.")
app.config["MAX_CONTENT_LENGTH"] = 200 * 1024 * 1024  # 200MB
app.config["WTF_CSRF_FIELD_NAME"] = "csrf_token"
app.logger.info(f"SECRET len: {len(app.secret_key or '')}")
RECAPTCHA_SITE_KEY = os.getenv("RECAPTCHA_SITE_KEY", "")
RECAPTCHA_SECRET_KEY = os.getenv("RECAPTCHA_SECRET_KEY")
app.logger.info(f"reCAPTCHA secret present: {bool(RECAPTCHA_SECRET_KEY)}")
app.logger.info(f"CFG RECAPTCHA_ENABLED={app.config.get('RECAPTCHA_ENABLED')}  "
                f"SITE_KEY_set={bool(app.config.get('RECAPTCHA_SITE_KEY'))}")
app.register_blueprint(analytics_bp)
app.register_blueprint(beacon_bp)
if env in ("dev", "development", "local"):
    app.config.from_object(DevelopmentConfig)
elif env in ("stage", "staging"):
    app.config.from_object(StagingConfig)
else:
    app.config.from_object(ProductionConfig)
app.register_blueprint(autofastdl_bp)

# trust proxy headers (nginx -> gunicorn)
from werkzeug.middleware.proxy_fix import ProxyFix
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1, x_prefix=1)

app.jinja_env.globals.update(
    RECAPTCHA_ENABLED=app.config.get("RECAPTCHA_ENABLED", True),
    RECAPTCHA_SITE_KEY=app.config.get("RECAPTCHA_SITE_KEY", "")
)

# ---------------------------
# Create Blueprint BEFORE adding routes to it
# ---------------------------
verify_bp = Blueprint("verify_bp", __name__)

# Rate limiting
limiter = Limiter(key_func=get_remote_address, storage_uri="redis://localhost:6379")
limiter.init_app(app)
# CSRF config
app.config["WTF_CSRF_ENABLED"] = True
app.config["WTF_CSRF_FIELD_NAME"] = "csrf_token"
app.config["WTF_CSRF_METHODS"] = ["POST", "PUT", "PATCH", "DELETE"]
csrf = CSRFProtect(app)

# Cache-busting stamp
app.config["BUILD_VERSION"] = str(int(time.time()))
SALT = os.environ.get("ANALYTICS_SALT", "CHANGE_ME_SALT").encode("utf-8")

beacon_bp = Blueprint("beacon", __name__)

from utilities.analytics import track

def get_mod(mod_id):
    from db import get_db_connection
    """Helper function to get a single mod by ID"""
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT m.*, g.name AS game_name,
            u.username AS uploader_username
        FROM mods m
        JOIN users u ON m.uploader_id = u.id
        JOIN games g ON m.game_id = g.id
        WHERE m.id = %s
    """, (mod_id,))
    mod = cursor.fetchone()
    conn.close()
    return mod

@beacon_bp.post("/api/analytics/beacon")
@csrf.exempt
def analytics_beacon():
    data = request.get_json(silent=True) or {}
    ev = data.get("event")
    if ev == "view_end":
        dwell = int(data.get("dwell_ms") or 0)
        track("view_end", extra={"dwell_ms": dwell})
    return jsonify(ok=True)

def _h(s: str | None) -> bytes | None:
    if not s:
        return None
    return hashlib.sha256(SALT + s.encode("utf-8")).digest()

def _host_only(ref: str | None) -> str | None:
    if not ref: return None
    try:
        u = urlparse(ref)
        return (u.netloc or "")[:120] or None
    except Exception:
        return None

def track(event_type: str, *, user_id=None, mod_id=None, game_id=None, extra=None) -> None:
    """
    Safe, non-blocking best-effort logger.
    Respects Do-Not-Track for anonymous users (optional toggle).
    """
    try:
        # Respect DNT if desired (skip for logged-in to keep creator analytics complete)
        if request.headers.get("DNT") == "1" and not getattr(request, "user", None):
            return

        ua = (request.headers.get("User-Agent") or "")[:300]
        ip = (request.headers.get("X-Forwarded-For") or request.remote_addr or "")[:100]
        ref = request.referrer or None
        # Flask session cookie (don’t store raw; hash it)
        raw_sid = request.cookies.get(current_app.config.get("SESSION_COOKIE_NAME", "session")) or ""
        sid_hash = _h(raw_sid) if raw_sid else None

        # keep referrer as full string if you want; I like storing host only in rollups
        # and full ref here truncated and w/out querystring if you prefer:
        # strip querystrings to avoid leaking PII via URLs
        if ref:
            ref = re.sub(r'\?.*$', '', ref)[:500]

        payload = (
            datetime.utcnow(), event_type, user_id, sid_hash, mod_id, game_id,
            ref, _h(ua), _h(ip), json.dumps(extra or {})
        )
        with get_db_connection() as cn, cn.cursor(dictionary=True) as cur:
            cur.execute("""
                INSERT INTO analytics_events
                    (ts, `type`, user_id, sid_hash, mod_id, game_id, ref_host, ua_hash, ip_hash, extra)
                VALUES
                    (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, payload)
            cn.commit()
    except MySQLError:
        # Never break user flow for analytics; swallow errors
        pass
    except Exception:
        pass

@app.before_request
def _debug_auth_cookies():
    if request.endpoint in {"login", "register"} and request.method in {"GET","POST"}:
        app.logger.info(
            f"🍪 session cookie present? {'session' in request.cookies} "
            f"scheme={request.scheme} host={request.host} "
            f"SESSION_COOKIE_DOMAIN={app.config.get('SESSION_COOKIE_DOMAIN')}"
        )

@app.errorhandler(CSRFError)
def handle_csrf_error(e):
    app.logger.warning(
        f"❌ CSRF failed: {e.description} | method={request.method} "
        f"path={request.path} endpoint={request.endpoint} "
        f"form_keys={list(request.form.keys())}"
    )
    flash("Security check failed (CSRF). Refresh and try again.", "danger")
    return redirect(request.referrer or url_for("home")), 303

@app.before_request
def _log_posts():
    if request.method != "GET":
        app.logger.info(
            f"➡️ {request.method} {request.path} endpoint={request.endpoint} "
            f"auth={getattr(current_user,'is_authenticated',False)}"
        )

from flask_wtf.csrf import validate_csrf

from flask import request, redirect, url_for, flash, jsonify
from flask_login import login_required, current_user
from flask_wtf.csrf import validate_csrf
import bleach

@app.route("/mod/<int:mod_id>/comment", methods=["POST"])
@login_required
def post_comment(mod_id):
    from db import get_db_connection
    raw = request.form.get("comment", "").strip()
    
    if not raw:
        if _wants_json():
            return jsonify({"ok": False, "error": "Comment cannot be empty."}), 400
        flash("Comment cannot be empty.", "warning")
        return redirect(url_for("mod_page", mod_id=mod_id) + "#comments")
    
    content = bleach.clean(raw, tags=[], attributes={}, strip=True)
    content = content.replace('\n', '<br>')
    content = content.replace('\r\n', '<br>')
    
    ok_clean, reason = is_comment_clean(content)
    if not ok_clean:
        if _wants_json():
            return jsonify({"ok": False, "error": reason}), 400
        flash(reason, "warning")
        return redirect(url_for("mod_page", mod_id=mod_id) + "#comments")

    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO mod_comments (mod_id, user_id, comment, created_at, likes)
            VALUES (%s, %s, %s, NOW(), 0)
            """,
            (mod_id, current_user.id, content),
        )
        conn.commit()
        app.logger.info(f"Comment inserted for mod {mod_id}")
        
    except Exception as e:
        app.logger.exception("Failed to insert comment")
        msg = "Couldn't post comment. Try again."
        if _wants_json():
            return jsonify({"ok": False, "error": msg}), 500
        flash(msg, "danger")
        return redirect(url_for("mod_page", mod_id=mod_id) + "#comments")
    finally:
        try:
            cur.close()
            conn.close()
        except Exception:
            pass

    if _wants_json():
        return jsonify({"ok": True, "message": "Comment posted."}), 201
    flash("Comment posted!", "success")
    return redirect(url_for("mod_page", mod_id=mod_id) + "#comments")

# Update your content filter to handle <br> tags:
def is_comment_clean(comment):
    # Remove <br> tags for content checking since we added them
    check_content = comment.replace('<br>', '\n').lower()
    
    if len(check_content.strip()) < MIN_COMMENT_LENGTH:
        return False, "Comment too short. Add more detail."
    
    for banned in BANNED_KEYWORDS:
        if banned in check_content:
            return False, f"Comment contains restricted content."
    
    return True, None

def _wants_json():
    # Treat fetch/XHR or JSON-preferring clients as API calls
    return (
        request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or request.is_json
        or request.accept_mimetypes.best == "application/json"
    )

    # ... original insert/commit ...

# Backblaze B2 env
info = InMemoryAccountInfo()
b2_api = B2Api(info)
B2_APPLICATION_KEY_ID = os.getenv("B2_KEY_ID")
B2_APPLICATION_KEY = os.getenv("B2_APPLICATION_KEY")
B2_BUCKET_NAME = os.getenv("B2_BUCKET_NAME", "leafmods-mods")
B2_PUBLIC_URL = os.getenv(
    "B2_PUBLIC_URL", f"https://cdn.leafmods.com/file/{B2_BUCKET_NAME}"
)

# SMTP / Site
SMTP_HOST = os.getenv("SMTP_HOST")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER")
SMTP_PASS = os.getenv("SMTP_PASS")
BASE_URL = os.getenv("BASE_URL", "http://localhost:5000")
SITE_NAME = os.getenv("SITE_NAME", "LeafMods")

# ---------------------------
# Auth & OAuth
# ---------------------------
bcrypt = Bcrypt(app)
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"

from flask_dance.contrib.google import make_google_blueprint, google
from flask_dance.contrib.github import make_github_blueprint, github

google_bp = make_google_blueprint(
    client_id=os.getenv("GOOGLE_CLIENT_ID"),
    client_secret=os.getenv("GOOGLE_CLIENT_SECRET"),
    redirect_to="google_login",
)
app.register_blueprint(google_bp, url_prefix="/login")

github_bp = make_github_blueprint(
    client_id=os.getenv("GITHUB_CLIENT_ID"),
    client_secret=os.getenv("GITHUB_CLIENT_SECRET"),
    redirect_to="github_login",
)
app.register_blueprint(github_bp, url_prefix="/login")

class User(UserMixin):
    def __init__(self, id, username, email, is_admin=False):
        self.id = id
        self.username = username
        self.email = email
        self.is_admin = is_admin

# -------- Verify (new flow) --------
@verify_bp.route("/verify-sent")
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
              <form method="post" action="{{ url_for('verify_bp.resend_pending') }}">
                <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                <input type="email" name="email" placeholder="you@example.com" required style="padding:8px;width:70%">
                <button style="padding:8px 14px;">Resend email</button>
              </form>
            </main>
            """,
            email=email,
            masked=masked,
        )

@login_manager.user_loader
def load_user(user_id):
    from db import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute(
        "SELECT id, username, email, is_admin FROM users WHERE id = %s", (user_id,)
    )
    row = cursor.fetchone()
    conn.close()
    if row:
        return User(row["id"], row["username"], row["email"], row["is_admin"])
    return None

# ---------------------------
# Utilities
# ---------------------------
SUPPORTED_DOMAINS = ["ko-fi.com", "patreon.com", "buymeacoffee.com", "gumroad.com", "paypal.me", "paypal.com"]
def is_valid_support_link(url):
    if "\\" in url:
        return False
    try:
        parsed = urlparse(url)
        host = parsed.hostname
    except ValueError:
        return False
    return parsed.scheme == "https" and bool(host) and any(
        host == domain or host.endswith("." + domain) for domain in SUPPORTED_DOMAINS
    )

@app.errorhandler(413)
def too_large(e): return "File is too large", 413

_slug_re = re.compile(r"[^a-z0-9]+")
def slugify(text: str) -> str:
    if not text:
        return "mod"
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = _slug_re.sub("-", text.lower()).strip("-")
    text = re.sub(r"-{2,}", "-", text)
    return text or "mod"

app.jinja_env.filters["slugify"] = slugify


def is_strong_password(pw):
    return (
        len(pw) >= 8
        and re.search(r"[A-Z]", pw)
        and re.search(r"\d", pw)
        and re.search(r"[^\w\s]", pw)
    )


def mask_email(email):
    try:
        name, domain = email.split("@", 1)
        if len(name) <= 2:
            name_mask = name[:1] + "*"
        else:
            name_mask = name[0] + "*" * (len(name) - 2) + name[-1]
        return f"{name_mask}@{domain}"
    except Exception:
        return email

def ensure_unique_username(base):
    from db import get_db_connection
    base = re.sub(r"[^a-zA-Z0-9_]", "_", base)[:24] or "user"
    conn = get_db_connection()
    cursor = conn.cursor()
    candidate = base
    i = 0
    while True:
        cursor.execute("SELECT 1 FROM users WHERE username=%s", (candidate,))
        if not cursor.fetchone():
            conn.close()
            return candidate
        i += 1
        candidate = f"{base}_{i}"

# ---------------------------
# Email helpers
# ---------------------------
# add near the top with other imports

def send_email_mailjet_api(to_addr: str, subject: str, html_body: str, text_body: str = None,
                          reply_to: str = "no.reply@leafmods.com") -> bool:
    """Send email via Mailjet HTTP API - no SMTP ports needed"""
    
    api_key = os.getenv("MAILJET_API_KEY")
    secret_key = os.getenv("MAILJET_SECRET_KEY")
    
    if not api_key or not secret_key:
        current_app.logger.error("❌ Mailjet API keys not set!")
        return False
    
    try:
        current_app.logger.info(f"🔄 Sending email via Mailjet API to {to_addr}")
        
        payload = {
            "Messages": [
                {
                    "From": {
                        "Email": reply_to,
                        "Name": SITE_NAME
                    },
                    "To": [
                        {
                            "Email": to_addr,
                            "Name": to_addr.split('@')[0]
                        }
                    ],
                    "Subject": subject,
                    "TextPart": text_body or "Please view this message in an HTML-capable client.",
                    "HTMLPart": html_body,
                    "ReplyTo": {
                        "Email": reply_to,
                        "Name": SITE_NAME
                    }
                }
            ]
        }
        
        response = requests.post(
            "https://api.mailjet.com/v3.1/send",
            json=payload,
            auth=(api_key, secret_key),
            timeout=30
        )
        
        if response.status_code == 200:
            current_app.logger.info("✅ Email sent successfully via Mailjet API!")
            return True
        else:
            current_app.logger.error(f"❌ Mailjet API error: {response.status_code} - {response.text}")
            return False
            
    except Exception as e:
        current_app.logger.error(f"❌ Error sending email via Mailjet: {e}")
        return False

send_email = send_email_mailjet_api

def make_verification_token():
    raw = secrets.token_urlsafe(32)                         # send to user
    hashed = hashlib.sha256(raw.encode()).hexdigest()       # store in DB
    return raw, hashed

def verification_link_pending(pending_id: int, raw_token: str):
    return f"{BASE_URL}/verify-pending?pid={pending_id}&token={raw_token}"

def send_verification_email_pending(pending_row) -> bool:
    from db import get_db_connection
    raw, hashed = make_verification_token()
    now = dt.datetime.utcnow()
    expires = now + dt.timedelta(hours=24)

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        """
        UPDATE pending_registrations
        SET token_hash=%s, sent_at=%s, expires_at=%s
        WHERE id=%s
        """,
        (hashed, now, expires, pending_row["id"]),
    )
    conn.commit()
    conn.close()

    link = verification_link_pending(pending_row["id"], raw)
    subject = f"Verify your {SITE_NAME} email"
    html = f"""
    <div style="font-family:system-ui,-apple-system,Segoe UI,Roboto">
      <h2>Verify your email</h2>
      <p>Hi {pending_row['username']}, click the button below to verify your address for {SITE_NAME}.</p>
      <p><a href="{link}" style="background:#10b981;color:#fff;padding:10px 16px;border-radius:8px;text-decoration:none;">Verify email</a></p>
      <p>If the button doesn’t work, paste this URL into your browser:</p>
      <code>{link}</code>
      <p>This link expires in 24 hours.</p>
      <hr><small>Replies go to Admin@leafmods.com</small>
    </div>
    """
    ok = send_email(pending_row["email"], subject, html, text_body=f"Verify your email: {link}\n(Expires in 24 hours)")
    if not ok:
        current_app.logger.warning("Verification email queued but SMTP send failed. User may need to use Resend.")
    return ok

# ---------------------------
# File utils (clam + B2 + images)
# ---------------------------
def clam_scan(path, timeout=120):
    for command in (
        ["clamdscan", "--no-summary", "--fdpass"],
        ["clamscan", "--no-summary", "--max-filesize=200M", "--max-scansize=200M"],
    ):
        try:
            result = subprocess.run(
                [*command, path], capture_output=True, text=True, timeout=timeout
            )
        except FileNotFoundError:
            continue
        except Exception:
            app.logger.exception("ClamAV scan failed")
            return False, "File could not be scanned. Try again later."

        if result.returncode == 0:
            return True, None
        if result.returncode == 1:
            return False, "Potential security threat detected"
        return False, "File could not be scanned. Try again later."

    if env in ("dev", "development", "local") and os.getenv("ALLOW_UNSCANNED_UPLOADS") == "1":
        app.logger.warning("Skipping malware scan because neither ClamAV binary is installed")
        return True, "scan skipped"
    return False, "File could not be scanned. Try again later."


def validate_mod_zip(path, filename):
    if not filename.lower().endswith(".zip"):
        return None, "Only .zip files are allowed!"
    try:
        with zipfile.ZipFile(path) as archive:
            if archive.testzip() is not None:
                return None, "Corrupted ZIP file."
            disallowed_exts = (".exe", ".dll", ".bat", ".js", ".vbs", ".scr", ".com")
            for name in archive.namelist():
                if name.lower().endswith(disallowed_exts):
                    return None, f"ZIP contains disallowed file: {name}"
    except (zipfile.BadZipFile, RuntimeError, EOFError, zlib.error):
        return None, "Invalid ZIP file."

    ok, reason = clam_scan(path, timeout=120)
    if not ok:
        return None, reason

    with open(path, "rb") as archive:
        return hashlib.file_digest(archive, "sha256").hexdigest(), None


def upload_to_b2(local_path, remote_path):
    app.logger.info("🔍 DEBUG: Starting B2 upload")
    if not (B2_APPLICATION_KEY_ID and B2_APPLICATION_KEY):
        app.logger.error("❌ B2 credentials missing!")
        return None
    if not os.path.exists(local_path):
        app.logger.error("❌ File does not exist")
        return None
    try:
        b2_api.authorize_account("production", B2_APPLICATION_KEY_ID, B2_APPLICATION_KEY)
        bucket = b2_api.get_bucket_by_name(B2_BUCKET_NAME)
        with open(local_path, "rb") as f:
            data = f.read()
        info = bucket.upload_bytes(data, remote_path)
        return f"{B2_PUBLIC_URL}/{remote_path}"
    except Exception as e:
        app.logger.error("❌ B2 upload failed: %s", e)
        app.logger.error(traceback.format_exc())
        return None

def save_web_images(file_storage, out_remote_prefix):
    app.logger.info(f"🔍 DEBUG: Starting image processing for prefix: {out_remote_prefix}")
    tmp_path = None; tmp800=None; tmp400=None
    try:
        with tempfile.NamedTemporaryFile(delete=False) as tmp:
            file_storage.save(tmp.name)
            tmp_path = tmp.name
        if not os.path.exists(tmp_path):
            return None, None
        with Image.open(tmp_path) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im800 = im.copy(); im800.thumbnail((800, 800))
            tmp800 = tempfile.NamedTemporaryFile(suffix=".webp", delete=False)
            im800.save(tmp800.name, "WEBP", quality=85, method=6)
            im400 = im.copy(); im400.thumbnail((400, 400))
            tmp400 = tempfile.NamedTemporaryFile(suffix=".webp", delete=False)
            im400.save(tmp400.name, "WEBP", quality=85, method=6)
        url800 = upload_to_b2(tmp800.name, out_remote_prefix + "-800.webp")
        url400 = upload_to_b2(tmp400.name, out_remote_prefix + "-400.webp")
        return url800, url400
    except Exception as e:
        app.logger.error("❌ save_web_images error: %s", e)
        app.logger.error(traceback.format_exc())
        return None, None
    finally:
        for p in [tmp_path, tmp800.name if tmp800 else None, tmp400.name if tmp400 else None]:
            try:
                if p and os.path.exists(p):
                    os.remove(p)
            except Exception:
                pass

import os, json, requests
from flask import request, current_app

RECAPTCHA_ENABLED = os.getenv("RECAPTCHA_ENABLED", "true").lower() == "true"
RECAPTCHA_SECRET  = os.getenv("RECAPTCHA_SECRET_KEY", "")

# utils/captcha.py
import json
import os
import requests
from flask import current_app, request

def _flag_enabled() -> bool:
    """
    Determine if reCAPTCHA is enabled.
    Priority: app config > env var (default True).
    Set RECAPTCHA_ENABLED=0 in env to bypass.
    """
    if current_app and current_app.config.get("RECAPTCHA_ENABLED") is not None:
        return bool(current_app.config.get("RECAPTCHA_ENABLED"))
    return os.getenv("RECAPTCHA_ENABLED", "1") not in ("0", "false", "False", "")

def _secret_key() -> str:
    if current_app:
        v = current_app.config.get("RECAPTCHA_SECRET_KEY")
        if v:
            return v
    return os.getenv("RECAPTCHA_SECRET_KEY", "")

def verify_recaptcha(token: str | None = None) -> bool:
    """
    Returns True if allowed to proceed (either bypassed or verified), else False.
    """
    if not _flag_enabled():
        # bypass in dev/test
        current_app.logger.warning("reCAPTCHA disabled via env/config; bypassing.")
        return True

    # accept explicit token or pull from request
    token = token or request.form.get("g-recaptcha-response") \
                 or (request.get_json(silent=True) or {}).get("g-recaptcha-response") \
                 or (request.get_json(silent=True) or {}).get("recaptcha")

    if not token:
        current_app.logger.warning("reCAPTCHA missing token in request.")
        return False

    secret = _secret_key()
    if not secret:
        current_app.logger.error("RECAPTCHA_SECRET_KEY not set; failing verification.")
        return False

    try:
        resp = requests.post(
            "https://www.google.com/recaptcha/api/siteverify",
            data={"secret": secret, "response": token},
            timeout=5
        )
        data = resp.json()
        current_app.logger.info("reCAPTCHA verify: %s", json.dumps({
            "success": data.get("success"),
            "challenge_ts": data.get("challenge_ts"),
            "hostname": data.get("hostname"),
            "score": data.get("score"),
            "action": data.get("action"),
            "error-codes": data.get("error-codes"),
        }))
        return bool(data.get("success"))
    except Exception as e:
        current_app.logger.exception("reCAPTCHA request failed: %s", e)
        return False

# ---------------------------
# Static setup
# ---------------------------
def ensure_mods_storage():
    mods_dir = os.path.join(app.static_folder, "mods")
    if os.path.islink(mods_dir): return
    os.makedirs(mods_dir, exist_ok=True)
    app.logger.warning("Created local static/mods directory.")

_asset_hash = {}
def _hash_file(p: Path):
    h = hashlib.md5()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""): h.update(chunk)
    return h.hexdigest()[:10]

def build_asset_map():
    static_dir = Path(app.static_folder)
    if not static_dir.exists(): return
    for p in static_dir.rglob("*.*"):
        if p.is_file():
            rel = str(p.relative_to(static_dir)).replace("\\", "/")
            _asset_hash[rel] = _hash_file(p)

@app.context_processor
def inject_asset_url():
    def asset_url(path):
        v = _asset_hash.get(path, "")
        return url_for("static", filename=path, v=v) if v else url_for("static", filename=path)
    return {"asset_url": asset_url}

@app.context_processor
def inject_keys():
    return {"RECAPTCHA_SITE_KEY": RECAPTCHA_SITE_KEY}
    
_initialized = False
@app.before_request
def _startup_once():
    global _initialized
    if not _initialized:
        ensure_mods_storage()
        build_asset_map()
        _initialized = True

# ---------------------------
# Routes
# ---------------------------
@app.route("/")
def home():
    from db import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT g.id, g.name, SUM(m.downloads) AS total_downloads
        FROM games g
        LEFT JOIN mods m ON g.id = m.game_id
        GROUP BY g.id, g.name
        ORDER BY total_downloads DESC
    """)
    games = cursor.fetchall()
    
    # Get bookmark status for each game if user is authenticated
    bookmarked_games = set()
    if current_user.is_authenticated:
        cursor.execute("SELECT game_id FROM game_bookmarks WHERE user_id = %s", (current_user.id,))
        bookmarked_games = {row["game_id"] for row in cursor.fetchall()}
    
    conn.close()
    return render_template("index.html", games=games, bookmarked_games=bookmarked_games)

@app.route("/img/games/<path:filename>")
def game_images(filename):
    return send_from_directory(os.path.join(app.static_folder, "img/games"), filename)

@app.route("/login", methods=["GET", "POST"])
@csrf.exempt
@limiter.limit("10 per minute", methods=["POST"])
def login():
    from db import get_db_connection

    next_page = request.form.get("next") or request.args.get("next") or url_for("home")
    if not next_page.startswith("/") or next_page.startswith(("//", "/\\")) or re.search(r"[\x00-\x1f\x7f]", next_page):
        next_page = url_for("home")
    error = None

    if request.method == "POST":
        # ✅ Only verify on POST
        if not verify_recaptcha():  # auto-extracts token or bypasses if disabled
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
            return redirect(url_for("login"))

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

@app.route("/register", methods=["GET", "POST"])
@csrf.exempt
@limiter.limit("10 per minute", methods=["POST"])
def register():
    from db import get_db_connection
    import logging, traceback
    from mysql.connector import IntegrityError

    app.logger.setLevel(logging.DEBUG)

    if request.method == "GET":
        app.logger.debug("GET /register UA=%s", request.headers.get("User-Agent"))
        return render_template("login.html")

    try:
        # ✅ Only verify on POST
        if not verify_recaptcha():  # auto-extracts token or bypasses if disabled
            flash("reCAPTCHA verification failed. Try again.", "danger")
            return redirect(url_for("register"))

        username = (request.form.get("username") or "").strip()
        email    = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        confirm  = request.form.get("confirm_password") or ""

        # ---- Validation
        if len(username) < 6:
            flash("Username must be at least 6 characters long.", "danger"); return redirect(url_for("register"))
        if not re.match(r"^[a-zA-Z0-9_]+$", username):
            flash("Username can only contain letters, numbers, and underscores.", "danger"); return redirect(url_for("register"))
        banned_usernames = [
            "admin","moderator","staff","support","system","owner","leafmods","kushmods",
            "fuck","shit","bitch","nigg","cunt","modmail","report","official","nazi",
            "hitler","porn","xxx","sex","root","superuser","webmaster","team","slave"
        ]
        if any(b in username.lower() for b in banned_usernames):
            flash("Username contains restricted words. Try something else.", "danger"); return redirect(url_for("register"))
        if password != confirm:
            flash("Passwords do not match.", "danger"); return redirect(url_for("register"))
        if not re.match(r"^[^@]+@[^@]+\.[^@]+$", email):
            flash("Please enter a valid email address.", "danger"); return redirect(url_for("register"))
        if not is_strong_password(password):
            flash("Password must be at least 8 chars, include an uppercase, a number, and a symbol.", "danger"); return redirect(url_for("register"))

        # ---- DB checks (users + pending)
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        app.logger.debug("DB connected")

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
            return redirect(url_for("register"))

        cursor.execute("SELECT 1 FROM users WHERE username=%s", (username,))
        if cursor.fetchone():
            cursor.close(); conn.close()
            flash("Username already taken.", "danger")
            return redirect(url_for("register"))

        cursor.execute("SELECT 1 FROM users WHERE email=%s", (email,))
        if cursor.fetchone():
            cursor.close(); conn.close()
            flash("Email already registered.", "danger")
            return redirect(url_for("register"))

        cursor.execute("SELECT * FROM pending_registrations WHERE email=%s", (email,))
        pending_by_email = cursor.fetchone()

        cursor.execute("SELECT * FROM pending_registrations WHERE username=%s", (username,))
        pending_by_username = cursor.fetchone()

        if pending_by_username and (not pending_by_email or pending_by_username["id"] != pending_by_email.get("id")):
            if pending_by_username["email"].lower() != email:
                cursor.close(); conn.close()
                flash("Username already taken.", "danger")
                return redirect(url_for("register"))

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
            app.logger.warning("IntegrityError during pending upsert: %s", e)
            cursor.execute("SELECT email FROM pending_registrations WHERE username=%s", (username,))
            row_u = cursor.fetchone()
            if row_u and row_u["email"].lower() != email:
                cursor.close(); conn.close()
                flash("Username already taken.", "danger")
                return redirect(url_for("register"))

            cursor.execute("SELECT username FROM pending_registrations WHERE email=%s", (email,))
            row_e = cursor.fetchone()
            if row_e and row_e["username"].lower() != username.lower():
                cursor.close(); conn.close()
                flash("This email is already pending with a different username. Use that username or wait a minute and try again.", "danger")
                return redirect(url_for("register"))

            cursor.execute("SELECT id FROM pending_registrations WHERE email=%s", (email,))
            row = cursor.fetchone()
            pending_id = row["id"] if row else None

        cursor.execute("SELECT * FROM pending_registrations WHERE id=%s", (pending_id,))
        pending_row = cursor.fetchone()
        cursor.close(); conn.close()

        ok = send_verification_email_pending(pending_row)
        if not ok:
            flash("We saved your sign-up, but couldn’t send the email right now. Use ‘Resend email’ in a few minutes.", "warning")

        return redirect(url_for("verify_bp.verify_sent", email=email))

    except Exception:
        app.logger.error("REGISTER 500:\n%s", traceback.format_exc())
        flash("Something went wrong while creating your account. Please try again.", "danger")
        return render_template("login.html"), 500

@verify_bp.route("/resend-pending", methods=["POST"])
@limiter.limit("3 per hour")
@csrf.exempt
def resend_pending():
    from db import get_db_connection
    email = (request.form.get("email") or "").strip().lower()
    if not re.match(r"^[^@]+@[^@]+\.[^@]+$", email):
        flash("Enter a valid email.", "danger")
        return redirect(url_for("verify_bp.verify_sent"))
    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    # cleanup expired first
    cur.execute("DELETE FROM pending_registrations WHERE expires_at < UTC_TIMESTAMP()")

    cur.execute("SELECT * FROM pending_registrations WHERE email=%s", (email,))
    pending = cur.fetchone()
    if not pending:
        conn.close()
        flash("No pending signup found for that email. Register again.", "warning")
        return redirect(url_for("register"))

    # simple per-email throttle: require 5 minutes between sends
    last_sent = pending.get("sent_at")
    if last_sent and (dt.datetime.utcnow() - last_sent).total_seconds() < 300:
        conn.close()
        flash("Please wait a few minutes before requesting another email.")
        return redirect(url_for("verify_bp.verify_sent", email=email))

    conn.close()
    send_verification_email_pending(pending)
    flash("Verification email sent.")
    return redirect(url_for("verify_bp.verify_sent", email=email))

@verify_bp.route("/verify-pending")
def verify_pending():
    from db import get_db_connection
    pid = request.args.get("pid", type=int)
    raw = request.args.get("token", type=str)
    if not pid or not raw:
        flash("Invalid verification link.")
        return redirect(url_for("login"))

    token_hash = hashlib.sha256(raw.encode()).hexdigest()
    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT * FROM pending_registrations WHERE id=%s", (pid,))
    pending = cur.fetchone()
    if not pending or not pending.get("token_hash"):
        conn.close()
        flash("Invalid or already used verification link.")
        return redirect(url_for("login"))

    if pending["token_hash"] != token_hash:
        conn.close()
        flash("Invalid verification token.")
        return redirect(url_for("login"))

    if pending.get("expires_at") and dt.datetime.utcnow() > pending["expires_at"]:
        conn.close()
        flash("Verification link has expired. Please resend a new one.")
        return redirect(url_for("verify_bp.verify_sent", email=pending["email"]))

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
        return redirect(url_for("account"))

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
    return redirect(url_for("account"))

# -------- Legacy verify for already-created users (kept) --------
@verify_bp.route("/resend-verification", methods=["POST"])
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
        return redirect(url_for("account"))

    # throttle per-user 5 minutes
    cur.execute("SELECT last_verification_resent_at FROM users WHERE id=%s", (current_user.id,))
    last = cur.fetchone()["last_verification_resent_at"]
    if last and (dt.datetime.utcnow() - last).total_seconds() < 300:
        conn.close()
        flash("Please wait a few minutes before requesting another email.")
        return redirect(url_for("account"))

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
    send_email(user["email"], subject, html, text_body=f"Verify your email: {link}\n(Expires in 24 hours)")
    conn.close()
    flash("Verification email sent.")
    return redirect(url_for("account"))

@verify_bp.route("/verify")
def verify_legacy_user_flow():
    from db import get_db_connection
    uid = request.args.get("uid", type=int)
    raw = request.args.get("token", type=str)
    if not uid or not raw:
        flash("Invalid verification link.")
        return redirect(url_for("login"))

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
        return redirect(url_for("login"))

    if user["email_verification_hash"] != token_hash:
        conn.close()
        flash("Invalid verification token.")
        return redirect(url_for("login"))

    if user["email_verification_expires_at"] and dt.datetime.utcnow() > user["email_verification_expires_at"]:
        conn.close()
        flash("Verification link has expired. Please resend a new one.")
        return redirect(url_for("account"))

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
    return redirect(url_for("account"))

# -------- OAuth finalizers --------
@app.route("/google_login")
def google_login():
    from db import get_db_connection
    if not google.authorized:
        flash("Google auth failed.")
        return redirect(url_for("login"))
    resp = google.get("/oauth2/v2/userinfo")
    if not resp.ok:
        flash("Could not fetch Google profile.")
        return redirect(url_for("login"))
    data = resp.json()
    email = (data.get("email") or "").lower()
    name_guess = (data.get("given_name") or data.get("name") or email.split("@")[0] or "user")
    if not email:
        flash("Google account has no email.")
        return redirect(url_for("login"))

    if data.get("verified_email") is not True:
        flash("Google has not verified your email address.", "danger")
        return redirect(url_for("login"))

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
    return redirect(url_for("account"))

@app.route("/github_login")
def github_login():
    from db import get_db_connection
    if not github.authorized:
        flash("GitHub auth failed.")
        return redirect(url_for("login"))

    # Find primary + verified email
    emails_resp = github.get("/user/emails")
    if not emails_resp.ok:
        flash("Could not fetch GitHub emails.")
        return redirect(url_for("login"))
    emails = emails_resp.json() or []
    primary_verified = next((e for e in emails if e.get("primary") and e.get("verified")), None)
    if not primary_verified:
        flash("Your GitHub account needs a primary verified email to sign in here. Please verify on GitHub.", "warning")
        return redirect(url_for("login"))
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
    return redirect(url_for("account"))

# -------- Mods / Upload --------
@app.route("/upload", methods=["GET", "POST"])
@limiter.limit("10 per minute")
@login_required
def upload():
    from db import get_db_connection
    if request.method == "GET":
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM games")
        games = cursor.fetchall()
        conn.close()
        return render_template("upload.html", games=games)

    try:
        mod_name = bleach.clean(request.form.get("mod_name", "").strip(), tags=[], attributes={}, strip=True)
        game_id = request.form.get("game_id")
        description = bleach.clean(request.form.get("description", "").strip(), tags=[], attributes={}, strip=True)
        tags = bleach.clean(request.form.get("tags", "").strip(), tags=[], attributes={}, strip=True)
        dependencies = bleach.clean(request.form.get("dependencies", "").strip(), tags=[], attributes={}, strip=True)
        version = bleach.clean(request.form.get("version", "").strip(), tags=[], attributes={}, strip=True)
        mod_file = request.files.get("mod_file")
        thumbnail_file = request.files.get("thumbnail")
        gallery_files = request.files.getlist("gallery_images")
        game_version = bleach.clean(request.form.get("game_version", "").strip(), tags=[], attributes={}, strip=True)

        if not mod_file or not mod_file.filename.lower().endswith(".zip"):
            return jsonify({"ok": False, "error": "Only .zip files are allowed!"}), 400

        safe_mod_filename = secure_filename(mod_file.filename)
        if "/" in safe_mod_filename or "\\" in safe_mod_filename:
            return jsonify({"ok": False, "error": "Invalid filename!"}), 400

        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("SELECT 1 FROM mods WHERE title = %s", (mod_name,))
        if cursor.fetchone():
            conn.close()
            return jsonify({"ok": False, "error": "Mod title already exists. Please choose a different name."}), 400

        cursor.execute(
            """
            SELECT COUNT(*) AS recent_uploads
            FROM mods
            WHERE uploader_id=%s AND created_at > DATE_SUB(NOW(), INTERVAL 1 HOUR)
            """,
            (current_user.id,),
        )
        if cursor.fetchone()["recent_uploads"] >= 5:
            conn.close()
            return jsonify({"ok": False, "error": "Upload limit exceeded. Please wait before uploading more mods."}), 400

        tmp_fd, tmp_path = tempfile.mkstemp(suffix=".zip")
        mod_file.save(tmp_path)
        file_hash, error = validate_mod_zip(tmp_path, mod_file.filename)
        if error:
            os.close(tmp_fd); os.remove(tmp_path); conn.close()
            return jsonify({"ok": False, "error": error}), 400

        cursor.execute("SELECT title, uploader_id FROM mods WHERE file_hash=%s", (file_hash,))
        duplicate_file = cursor.fetchone()
        if duplicate_file:
            os.close(tmp_fd); os.remove(tmp_path); conn.close()
            if duplicate_file["uploader_id"] == current_user.id:
                return jsonify({"ok": False, "error": "You have already uploaded this exact file."}), 400
            return jsonify({"ok": False, "error": f"This file has already been uploaded as '{duplicate_file['title']}'."}), 400

        cursor.execute("SELECT name FROM games WHERE id=%s", (game_id,))
        game = cursor.fetchone()
        if not game:
            os.close(tmp_fd); os.remove(tmp_path); conn.close()
            return jsonify({"ok": False, "error": "Game not found!"}), 400

        game_slug = slugify(game["name"])
        storage_prefix = f"{game_slug}/{slugify(mod_name)}-{secrets.token_hex(6)}"

        remote_zip = f"{storage_prefix}.zip"
        file_url = upload_to_b2(tmp_path, remote_zip)
        os.close(tmp_fd); os.remove(tmp_path)
        if not file_url:
            conn.close()
            return jsonify({"ok": False, "error": "Failed to upload to storage."}), 400

        thumbnail_url = None
        if thumbnail_file and thumbnail_file.filename:
            thumb_base = f"{storage_prefix}_thumb"
            t800, t400 = save_web_images(thumbnail_file, thumb_base)
            thumbnail_url = t800 or t400

        cursor.execute(
            """
            INSERT INTO mods (title, file_url, uploader_id, game_id, description, thumbnail_url, scan_status, version, game_version, file_hash)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """,
            (mod_name, file_url, current_user.id, game_id, description, thumbnail_url, "safe", version, game_version, file_hash),
        )
        mod_id = cursor.lastrowid

        gallery_files = [g for g in gallery_files if g and g.filename]
        for i, gallery_img in enumerate(gallery_files, start=1):
            if not gallery_img.filename.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".gif")):
                continue
            gallery_img.seek(0, 2); size = gallery_img.tell(); gallery_img.seek(0)
            if size > 10 * 1024 * 1024:
                continue
            gallery_base = f"{storage_prefix}_gallery_{i}"
            g800, g400 = save_web_images(gallery_img, gallery_base)
            url = g800 or g400
            if url:
                cursor.execute("INSERT INTO mod_images (mod_id, image_url) VALUES (%s,%s)", (mod_id, url))

        conn.commit()
        conn.close()

        return jsonify({"ok": True, "mod_id": mod_id, "redirect_url": url_for("mod_page", mod_id=mod_id)}), 201

    except Exception as e:
        app.logger.error("Upload error: %s", e)
        app.logger.error(traceback.format_exc())
        try:
            if "tmp_fd" in locals(): os.close(tmp_fd)
            if "tmp_path" in locals() and os.path.exists(tmp_path): os.remove(tmp_path)
        except Exception:
            pass
        try:
            if "conn" in locals(): conn.close()
        except Exception:
            pass
        return jsonify({"ok": False, "error": "An unexpected error occurred during upload."}), 500

@app.route("/mods/<int:game_id>")
def mods(game_id):
    from db import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # Pull game + counts (+ total downloads)
    cursor.execute("""
        SELECT
          g.*,
          (SELECT COUNT(*) FROM mods m WHERE m.game_id = g.id)                             AS mod_count,
          (SELECT COUNT(*) FROM game_bookmarks gb WHERE gb.game_id = g.id)                 AS bookmark_count,
          (SELECT COALESCE(SUM(m2.downloads), 0) FROM mods m2 WHERE m2.game_id = g.id)     AS total_downloads
        FROM games g
        WHERE g.id = %s
        LIMIT 1
    """, (game_id,))
    game = cursor.fetchone()
    if not game:
        conn.close()
        abort(404)

    cursor.execute("""
        SELECT *
        FROM mods
        WHERE game_id = %s
        ORDER BY downloads DESC
    """, (game_id,))
    mods_list = cursor.fetchall()

    game_bookmarked = False
    bookmarked_mods = set()
    if current_user.is_authenticated:
        cursor.execute("""
            SELECT 1 FROM game_bookmarks
            WHERE user_id = %s AND game_id = %s
            LIMIT 1
        """, (current_user.id, game_id))
        game_bookmarked = cursor.fetchone() is not None

        cursor.execute("""
            SELECT mb.mod_id
            FROM mod_bookmarks mb
            JOIN mods m ON mb.mod_id = m.id
            WHERE mb.user_id = %s AND m.game_id = %s
        """, (current_user.id, game_id))
        bookmarked_mods = {row["mod_id"] for row in cursor.fetchall()}

    conn.close()

    return render_template(
        "mods.html",
        game=game,
        mods=mods_list,
        game_bookmarked=game_bookmarked,
        bookmarked_mods=bookmarked_mods,
        user=session.get("user")
    )

@app.route("/mod/<int:mod_id>")
def mod_page(mod_id):
    from db import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT m.*, g.name AS game_name,
               u.username AS uploader_username,
               u.kofi_link AS uploader_kofi_link,
               u.patreon_link AS uploader_patreon_link,
               u.paypal_link AS uploader_paypal_link
        FROM mods m
        JOIN users u ON m.uploader_id = u.id
        JOIN games g ON m.game_id = g.id
        WHERE m.id = %s
    """, (mod_id,))
    mod = cursor.fetchone()
    
    if not mod:
        conn.close()
        abort(404)
    
    # comments
    cursor.execute("""
        SELECT mc.id, mc.comment, mc.created_at, mc.likes, u.username
        FROM mod_comments mc
        JOIN users u ON mc.user_id = u.id
        WHERE mc.mod_id = %s
        ORDER BY mc.likes DESC, mc.created_at DESC
    """, (mod_id,))
    comments = cursor.fetchall()
    
    # user interactions
    if current_user.is_authenticated:
        cursor.execute("SELECT 1 FROM mod_votes WHERE mod_id = %s AND user_id = %s", (mod_id, current_user.id))
        user_liked_mod = cursor.fetchone() is not None
        cursor.execute("SELECT comment_id FROM comment_votes WHERE user_id = %s", (current_user.id,))
        liked_comments = {row["comment_id"] for row in cursor.fetchall()}
        # Check if mod is bookmarked
        cursor.execute("SELECT 1 FROM mod_bookmarks WHERE user_id = %s AND mod_id = %s",
                      (current_user.id, mod_id))
        mod_bookmarked = cursor.fetchone() is not None
    else:
        user_liked_mod = False
        liked_comments = set()
        mod_bookmarked = False
    
    # gallery
    cursor.execute("SELECT image_url FROM mod_images WHERE mod_id = %s", (mod_id,))
    gallery_rows = cursor.fetchall()
    mod["gallery"] = [row["image_url"] for row in gallery_rows]
    
    conn.close()
    game = {"id": mod["game_id"], "name": mod["game_name"]}
    
    return render_template("mod_page.html",
                          mod=mod,
                          game=game,
                          comments=comments,
                          liked_comments=liked_comments,
                          user_liked_mod=user_liked_mod,
                          mod_bookmarked=mod_bookmarked,
                          user=session.get("user"))

@app.route("/mods/<int:game_id>/<int:mod_id>/download")
def download_page(game_id, mod_id):
    from db import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM mods WHERE id=%s AND game_id=%s", (mod_id, game_id))
    mod = cursor.fetchone()
    conn.close()
    if not mod:
        abort(404)
    return render_template("download.html", mod=mod, user=session.get("user"))

@app.route("/download/<int:mod_id>")
@limiter.limit("5 per minute")
def download_mod(mod_id):
    from db import get_db_connection
    # Bot protection
    ua = (request.headers.get("User-Agent") or "").lower()
    if any(bad in ua for bad in ("python-requests", "curl", "wget")):
        abort(403)
    
    # Get mod from database
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM mods WHERE id=%s", (mod_id,))
    mod = cursor.fetchone()
    
    if not mod:
        conn.close()
        return "Mod not found", 404
    
    # Update download count
    cursor.execute("UPDATE mods SET downloads = downloads + 1 WHERE id=%s", (mod_id,))
    conn.commit()
    conn.close()
    
    # Analytics tracking
    uid = current_user.id if current_user.is_authenticated else None
    track("download", user_id=uid, mod_id=mod["id"], game_id=mod["game_id"])
    
    # Redirect to file
    return redirect(mod["file_url"])

@app.route("/edit/<int:mod_id>", methods=["GET", "POST"])
@login_required
def edit_mod(mod_id):
    from db import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute(
        """
        SELECT m.*, g.name AS game_name
        FROM mods m
        JOIN games g ON m.game_id = g.id
        WHERE m.id = %s AND m.uploader_id = %s
        """,
        (mod_id, current_user.id),
    )
    mod = cursor.fetchone()
    if not mod:
        conn.close()
        abort(404)

    if request.method == "GET":
        conn.close()
        return render_template("edit_mod.html", mod=mod)

    # ----- POST -----
    title = bleach.clean(request.form.get("mod_name", "").strip(), tags=[], attributes={}, strip=True)
    description = bleach.clean(request.form.get("description", "").strip(), tags=[], attributes={}, strip=True)
    version = bleach.clean(request.form.get("version", "").strip(), tags=[], attributes={}, strip=True)
    tags_text = bleach.clean(request.form.get("tags", "").strip(), tags=[], attributes={}, strip=True)
    dependencies = bleach.clean(request.form.get("dependencies", "").strip(), tags=[], attributes={}, strip=True)
    mod_file = request.files.get("mod_file")
    thumbnail = request.files.get("thumbnail")
    game_version = bleach.clean(request.form.get("game_version", "").strip(), tags=[], attributes={}, strip=True)

    update_fields = {
        "title": title,
        "description": description,
        "version": version,
        "game_version": game_version,
        "tags": tags_text,
        "dependencies": dependencies,
    }

    game_slug = slugify(mod["game_name"])
    storage_prefix = f'{game_slug}/{slugify(title or mod["title"])}-{secrets.token_hex(6)}'

    # optional new zip
    if mod_file and mod_file.filename:
        with tempfile.NamedTemporaryFile(suffix=".zip") as tmp_z:
            mod_file.save(tmp_z.name)
            file_hash, error = validate_mod_zip(tmp_z.name, mod_file.filename)
            if not error:
                cursor.execute("SELECT 1 FROM mods WHERE file_hash=%s AND id<>%s", (file_hash, mod_id))
                if cursor.fetchone():
                    error = "This file has already been uploaded for another mod."
            if not error:
                new_url = upload_to_b2(tmp_z.name, f"{storage_prefix}.zip")
                if not new_url:
                    error = "Failed to upload to storage."
            if error:
                flash(error, "danger")
                conn.close()
                return redirect(url_for("edit_mod", mod_id=mod_id))

        update_fields["file_url"] = new_url
        update_fields["file_hash"] = file_hash

    # optional new thumbnail
    if thumbnail and thumbnail.filename:
        base = f"{storage_prefix}_thumb"
        t800, t400 = save_web_images(thumbnail, base)
        if t800 or t400:
            update_fields["thumbnail_url"] = t800 or t400

    sql = "UPDATE mods SET " + ", ".join([f"{field} = %s" for field in update_fields.keys()]) + " WHERE id = %s"
    values = list(update_fields.values()) + [mod_id]

    try:
        cursor.execute(sql, values)
        conn.commit()
    except Exception as e:
        app.logger.error("SQL update failed: %s", e)
        conn.rollback()
        conn.close()
        abort(500)
    finally:
        conn.close()

    # analytics (best-effort)
    try:
        track("edit", user_id=current_user.id, mod_id=mod_id)
    except Exception:
        current_app.logger.debug("track(edit) failed", exc_info=True)

    return redirect(url_for("account"))

# -------- Comments & Likes --------
BANNED_KEYWORDS = [
    "nigg", "fagg", "kike", "chink", "coon", "wetback", "spic", "towelhead",
    "sandnigg", "heil hitler", "white power", "gas the", "kill all", "jewish scum",
    "porn", "xxx", "onlyfans", "nudes", "blowjob", "dick pic", "pussy", "anal", "cum", "cock",
    "buy now", "free robux", "click here", "bit.ly", "cash app", "venmo me", "paypal me", "telegram",
    "visit my", "get rich quick", "hot singles", "crypto giveaway",
    "http://", "https://", ".onion", ".ru", "t.me/",
    "kill yourself", "kys", "die in a fire", "retard", "mentally ill", "autist", "rape",
    "white genocide", "great replacement", "the holocaust didn’t happen",
    "<script", "</script", "onerror=", "onload=", "document.cookie", "alert(", "eval(", "fetch(", "window.location"
]
MIN_COMMENT_LENGTH = 5

def is_comment_clean(comment):
    lower = comment.lower()
    if len(lower.strip()) < MIN_COMMENT_LENGTH:
        return False, "Comment too short. Add more detail."
    for banned in BANNED_KEYWORDS:
        if banned in lower:
            return False, f"Comment contains restricted content (matched: '{banned}')"
    return True, None

from flask_wtf.csrf import validate_csrf  # keep this import
# DO NOT import csrf_exempt

@app.route("/mod/<int:mod_id>/like", methods=["POST"])
@login_required
def toggle_mod_like(mod_id):
    from db import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT id FROM mod_votes WHERE mod_id=%s AND user_id=%s", (mod_id, current_user.id))
    vote = cursor.fetchone()
    if vote:
        cursor.execute("DELETE FROM mod_votes WHERE id=%s", (vote["id"],))
        cursor.execute("UPDATE mods SET upvotes = upvotes - 1 WHERE id=%s AND upvotes > 0", (mod_id,))
    else:
        cursor.execute("INSERT INTO mod_votes (mod_id, user_id) VALUES (%s,%s)", (mod_id, current_user.id))
        cursor.execute("UPDATE mods SET upvotes = upvotes + 1 WHERE id=%s", (mod_id,))
    conn.commit()
    conn.close()
    return redirect(request.referrer or url_for("mod_page", mod_id=mod_id))

@app.route("/comment/<int:comment_id>/like", methods=["POST"])
@login_required
def toggle_comment_like(comment_id):
    from db import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT id FROM comment_votes WHERE comment_id=%s AND user_id=%s", (comment_id, current_user.id))
    vote = cursor.fetchone()
    if vote:
        cursor.execute("DELETE FROM comment_votes WHERE id=%s", (vote["id"],))
        cursor.execute("UPDATE mod_comments SET likes = likes - 1 WHERE id=%s AND likes > 0", (comment_id,))
    else:
        cursor.execute("INSERT INTO comment_votes (comment_id, user_id) VALUES (%s,%s)", (comment_id, current_user.id))
        cursor.execute("UPDATE mod_comments SET likes = likes + 1 WHERE id=%s", (comment_id,))
    conn.commit()
    conn.close()
    return redirect(request.referrer or url_for("home"))

# -------- Account / Admin --------
@app.route("/account")
@login_required
def account():
    from db import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM mods WHERE uploader_id=%s", (current_user.id,))
    user_mods = cursor.fetchall()
    mod_count = len(user_mods)
    if mod_count == 0:
        flash("You must upload a mod before setting a support link.", "error")
    upload_count = mod_count
    download_total = sum((mod["downloads"] or 0) for mod in user_mods)
    conn.close()
    return render_template(
        "account.html",
        user=current_user, user_mods=user_mods,
        upload_count=upload_count, download_total=download_total,
        user_has_mods=(mod_count > 0)
    )

@app.route("/user/<username>")
def user_profile(username):
    from db import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM users WHERE username=%s", (username,))
    user = cursor.fetchone()
    if not user:
        conn.close(); abort(404)
    cursor.execute(
        """
        SELECT mods.*, games.name AS game_name
        FROM mods
        JOIN games ON mods.game_id = games.id
        WHERE uploader_id=%s
        """,
        (user["id"],),
    )
    mods = cursor.fetchall()
    conn.close()
    return render_template("user_profile.html", user=user, mods=mods)

def admin_required(func):
    from functools import wraps
    @wraps(func)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated or not getattr(current_user, "is_admin", False):
            abort(403)
        return func(*args, **kwargs)
    return wrapper

@app.route("/admin", methods=["GET"])
@login_required
@admin_required
def admin_panel():
    from db import get_db_connection
    search_query = request.args.get("q", "").strip().lower()
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    mods = []; users = []; comments = []
    if search_query:
        cursor.execute("SELECT * FROM mods WHERE LOWER(title) LIKE %s", (f"%{search_query}%",))
        mods = cursor.fetchall()
        cursor.execute(
            "SELECT * FROM users WHERE LOWER(username) LIKE %s OR LOWER(email) LIKE %s",
            (f"%{search_query}%", f"%{search_query}%"),
        )
        users = cursor.fetchall()
        cursor.execute(
            """
            SELECT mc.*, u.username, m.title AS mod_title, m.id AS mod_id
            FROM mod_comments mc
            JOIN users u ON mc.user_id = u.id
            JOIN mods m ON mc.mod_id = m.id
            WHERE LOWER(mc.comment) LIKE %s OR LOWER(u.username) LIKE %s OR LOWER(m.title) LIKE %s
            ORDER BY mc.created_at DESC
            """,
            (f"%{search_query}%", f"%{search_query}%", f"%{search_query}%"),
        )
        comments = cursor.fetchall()
    else:
        cursor.execute(
            """
            SELECT m.*, u.username AS uploader_name
            FROM mods m
            JOIN users u ON m.uploader_id = u.id
            ORDER BY m.created_at DESC
            """
        )
        mods = cursor.fetchall()
        cursor.execute("SELECT * FROM users WHERE is_banned = 0 ORDER BY id DESC")
        users = cursor.fetchall()
        cursor.execute(
            """
            SELECT mc.*, u.username, m.title AS mod_title, m.id AS mod_id
            FROM mod_comments mc
            JOIN users u ON mc.user_id = u.id
            JOIN mods m ON mc.mod_id = m.id
            ORDER BY mc.created_at DESC
            """
        )
        comments = cursor.fetchall()

    conn.close()
    return render_template("admin.html", mods=mods, users=users, comments=comments, query=search_query)

@app.route("/admin/delete_mod/<int:mod_id>", methods=["POST"])
@login_required
@admin_required
def delete_mod(mod_id):
    from db import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM mods WHERE id=%s", (mod_id,))
    conn.commit()
    conn.close()
    return redirect(url_for("admin_panel"))

@app.route("/admin/delete_comment/<int:comment_id>", methods=["POST"])
@login_required
@admin_required
def delete_comment(comment_id):
    from db import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM mod_comments WHERE id=%s", (comment_id,))
    conn.commit()
    conn.close()
    return redirect(url_for("admin_panel"))

@app.route("/ban/<int:user_id>", methods=["POST"])
@login_required
@admin_required
def ban_user(user_id):
    from db import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET is_banned=1 WHERE id=%s", (user_id,))
    conn.commit()
    conn.close()
    flash("User has been banned.", "success")
    return redirect(url_for("admin_panel"))

@app.route("/logout")
@login_required
def logout():
    session.pop("user", None)
    logout_user()
    return redirect(url_for("home"))

# -------- Misc --------
@app.route('/search')
def search():
    from db import get_db_connection
    query = request.args.get('q')
    game_id = request.args.get('game_id')  # Optional game filter
    
    if not query:
        return jsonify({'games': [], 'mods': []})
    
    try:
        query = query.lower()
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        
        # Search games (only if no game_id filter)
        games = []
        if not game_id:
            cursor.execute("SELECT * FROM games WHERE LOWER(name) LIKE %s", ('%' + query + '%',))
            games = cursor.fetchall()
        
        # Search mods
        if game_id:
            cursor.execute("""
                SELECT m.*, u.username as uploader_username 
                FROM mods m 
                JOIN users u ON m.uploader_id = u.id 
                WHERE m.game_id = %s AND LOWER(m.title) LIKE %s 
                ORDER BY m.downloads DESC
            """, (game_id, '%' + query + '%'))
        else:
            cursor.execute("""
                SELECT m.*, u.username as uploader_username 
                FROM mods m 
                JOIN users u ON m.uploader_id = u.id 
                WHERE LOWER(m.title) LIKE %s 
                ORDER BY m.downloads DESC
            """, ('%' + query + '%',))
        mods = cursor.fetchall()
        
        # Add bookmark status
        bookmarked_games = set()
        bookmarked_mods = set()
        if current_user.is_authenticated:
            cursor.execute("SELECT game_id FROM game_bookmarks WHERE user_id = %s", (current_user.id,))
            bookmarked_games = {row["game_id"] for row in cursor.fetchall()}
            cursor.execute("SELECT mod_id FROM mod_bookmarks WHERE user_id = %s", (current_user.id,))
            bookmarked_mods = {row["mod_id"] for row in cursor.fetchall()}
        
        # Add bookmark status to results
        for game in games:
            game['is_bookmarked'] = game['id'] in bookmarked_games
        for mod in mods:
            mod['is_bookmarked'] = mod['id'] in bookmarked_mods
        
        conn.close()
        
        # Analytics tracking
        track("search", extra={"q": query, "n": len(games) + len(mods)})
        
        return jsonify({'games': games, 'mods': mods})
        
    except Exception as e:
        print("Error in /search route:", e)
        return jsonify({'error': str(e)}), 500

@app.route("/privacy-policy")
def privacy_policy():
    return render_template("privacy-policy.html")

@app.after_request
def add_header(response):
    if request.endpoint in {"login", "register", "verify_bp.verify_sent"}:
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
    elif "static" in request.path:
        response.headers["Cache-Control"] = "public, max-age=604800"
    return response

@app.route('/set_kofi_link', methods=['POST'])
@login_required
def set_kofi_link():
    from db import get_db_connection
    link = (request.form.get('kofi_link') or '').strip()
    
    print(f"DEBUG - Received Ko-fi link: '{link}'")  # Debug
    print(f"DEBUG - User ID: {current_user.id}")     # Debug
    
    if link and not is_valid_support_link(link):
        print("DEBUG - Invalid link")  # Debug
        flash("Unsupported link. Use Ko-fi / Patreon / BMC / Gumroad / PayPal.", "danger")
        return redirect(url_for('account'))
    
    conn = get_db_connection()
    cur = conn.cursor()
    print(f"DEBUG - About to execute UPDATE with link='{link}' and user_id={current_user.id}")  # Debug
    cur.execute("UPDATE users SET kofi_link=%s WHERE id=%s", (link, current_user.id))
    rows_affected = cur.rowcount
    print(f"DEBUG - Rows affected: {rows_affected}")  # Debug
    conn.commit()
    conn.close()
    
    flash("Ko-fi link updated!", "success")
    return redirect(url_for('account'))

@app.route('/set_patreon_link', methods=['POST'])
@login_required
def set_patreon_link():
    from db import get_db_connection
    link = (request.form.get('patreon_link') or '').strip()
    if link and not is_valid_support_link(link):
        flash("Unsupported link. Use Ko-fi / Patreon / BMC / Gumroad / PayPal.", "danger")
        return redirect(url_for('account'))
    conn = get_db_connection(); cur = conn.cursor()
    cur.execute("UPDATE users SET patreon_link=%s WHERE id=%s", (link, current_user.id))
    conn.commit(); conn.close()
    flash("Patreon link updated!", "success")
    return redirect(url_for('account'))

@app.route('/set_paypal_link', methods=['POST'])
@login_required
def set_paypal_link():
    from db import get_db_connection
    link = (request.form.get('paypal_link') or '').strip()
    if link and not is_valid_support_link(link):
        flash("Unsupported link. Use Ko-fi / Patreon / BMC / Gumroad / PayPal.", "danger")
        return redirect(url_for('account'))
    conn = get_db_connection(); cur = conn.cursor()
    cur.execute("UPDATE users SET paypal_link=%s WHERE id=%s", (link, current_user.id))
    conn.commit(); conn.close()
    flash("PayPal link updated!", "success")
    return redirect(url_for('account'))

# register blueprint first
app.register_blueprint(verify_bp)

# Replace your existing password routes with these:

@app.route("/forgot-password", methods=["GET", "POST"])
@limiter.limit("5 per hour")
@csrf.exempt
def forgot_password():
    from db import get_db_connection
    """Password reset request - for logged-out users"""
    if request.method == "GET":
        return render_template("forgot_password.html")
    
    email = (request.form.get("email") or "").strip().lower()
    
    if not re.match(r"^[^@]+@[^@]+\.[^@]+$", email):
        flash("Please enter a valid email address.", "danger")
        return redirect(url_for("forgot_password"))
    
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
        
        send_email(user["email"], subject, html_body, f"Reset: {reset_link}")
        current_app.logger.info(f"Password reset sent to {email}")
    
    conn.close()
    flash(success_msg, "success")
    return redirect(url_for("forgot_password"))

@app.route("/reset-password", methods=["GET", "POST"])
@csrf.exempt
def reset_password():
    from db import get_db_connection
    """Handle password reset with token"""
    uid = request.args.get("uid", type=int)
    token = request.args.get("token", type=str)
    
    if not uid or not token:
        flash("Invalid password reset link.", "danger")
        return redirect(url_for("login"))
    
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
        return redirect(url_for("login"))
    
    if user["password_reset_hash"] != token_hash:
        conn.close()
        flash("Invalid password reset token.", "danger")
        return redirect(url_for("login"))
    
    if user.get("password_reset_expires") and dt.datetime.utcnow() > user["password_reset_expires"]:
        conn.close()
        flash("Password reset link has expired.", "danger")
        return redirect(url_for("forgot_password"))
    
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
    return redirect(url_for("login"))

@app.route("/change-password", methods=["GET", "POST"])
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
    
    send_success = send_email(user["email"], subject, html_body, f"Change password: {reset_link}")
    current_app.logger.info(f"Email send attempt - Success: {send_success}")
    
    if send_success:
        flash("We've sent you an email with a link to change your password.", "success")
    else:
        flash("Error sending email. Try again later.", "danger")
    
    return redirect(url_for("account"))

@app.route("/bookmarks")
@login_required
def bookmarks():
    from db import get_db_connection
    """Display user's bookmarked games and mods"""
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    # Get bookmarked games
    cursor.execute("""
        SELECT g.id, g.name, gb.created_at as bookmarked_at,
               SUM(m.downloads) AS total_downloads
        FROM game_bookmarks gb
        JOIN games g ON gb.game_id = g.id
        LEFT JOIN mods m ON g.id = m.game_id
        WHERE gb.user_id = %s
        GROUP BY g.id, g.name, gb.created_at
        ORDER BY gb.created_at DESC
    """, (current_user.id,))
    bookmarked_games = cursor.fetchall()
    
    # Get bookmarked mods
    cursor.execute("""
        SELECT m.id, m.title, m.thumbnail_url, m.description, m.downloads,
               g.name as game_name, mb.created_at as bookmarked_at
        FROM mod_bookmarks mb
        JOIN mods m ON mb.mod_id = m.id
        JOIN games g ON m.game_id = g.id
        WHERE mb.user_id = %s
        ORDER BY mb.created_at DESC
    """, (current_user.id,))
    bookmarked_mods = cursor.fetchall()
    
    conn.close()
    return render_template("bookmarks.html", 
                         bookmarked_games=bookmarked_games, 
                         bookmarked_mods=bookmarked_mods)

@app.route("/bookmark_game/<int:game_id>", methods=["POST"])
@login_required
def toggle_game_bookmark(game_id):
    from db import get_db_connection
    """Toggle bookmark status for a game"""
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    # Check if already bookmarked
    cursor.execute("SELECT id FROM game_bookmarks WHERE user_id = %s AND game_id = %s", 
                   (current_user.id, game_id))
    bookmark = cursor.fetchone()
    
    if bookmark:
        # Remove bookmark
        cursor.execute("DELETE FROM game_bookmarks WHERE id = %s", (bookmark["id"],))
        bookmarked = False
        flash("Game removed from bookmarks", "info")
    else:
        # Add bookmark
        cursor.execute("INSERT INTO game_bookmarks (user_id, game_id) VALUES (%s, %s)", 
                       (current_user.id, game_id))
        bookmarked = True
        flash("Game bookmarked!", "success")
    
    conn.commit()
    conn.close()
    
    # Return JSON for AJAX calls, otherwise redirect
    if request.headers.get('Content-Type') == 'application/json' or request.is_json:
        return jsonify({"bookmarked": bookmarked})
    
    return redirect(request.referrer or url_for('mods', game_id=game_id))

@app.route("/bookmark_mod/<int:mod_id>", methods=["POST"])
@login_required
def toggle_mod_bookmark(mod_id):
    from db import get_db_connection
    """Toggle bookmark status for a mod"""
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    cursor.execute("SELECT id FROM mod_bookmarks WHERE user_id = %s AND mod_id = %s", 
                   (current_user.id, mod_id))
    bookmark = cursor.fetchone()
    
    if bookmark:
        cursor.execute("DELETE FROM mod_bookmarks WHERE id = %s", (bookmark["id"],))
        bookmarked = False
        flash("Mod removed from bookmarks", "info")
    else:
        cursor.execute("INSERT INTO mod_bookmarks (user_id, mod_id) VALUES (%s, %s)", 
                       (current_user.id, mod_id))
        bookmarked = True
        flash("Mod bookmarked!", "success")
    
    conn.commit()
    conn.close()
    
    if request.headers.get('Content-Type') == 'application/json' or request.is_json:
        return jsonify({"bookmarked": bookmarked})
    
    return redirect(request.referrer or url_for('mod_page', mod_id=mod_id))

# in app.py (or your admin blueprint)
from flask import request, jsonify, render_template
from flask_login import login_required, current_user

def admin_required():
    from functools import wraps
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **k):
            if not current_user.is_authenticated or not getattr(current_user, "is_admin", False):
                abort(403)
            return fn(*a, **k)
        return wrapper
    return deco

def _parse_date_params():
    # defaults: last 30 days
    from datetime import date, timedelta
    s = request.args.get("start")
    e = request.args.get("end")
    if not s or not e:
        end = date.today()
        start = end - timedelta(days=29)
    else:
        start = date.fromisoformat(s)
        end = date.fromisoformat(e)
    # inclusive range on day
    return start, end

def _parse_filters():
    game_id = request.args.get("game_id", type=int)
    mod_id  = request.args.get("mod_id", type=int)
    return game_id, mod_id

@app.route("/admin/analytics")
@login_required
@admin_required()
def admin_analytics_page():
    # fetch games for dropdown
    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT id, name FROM games ORDER BY name")
    games = cur.fetchall()
    cur.close(); conn.close()
    return render_template("admin_analytics.html", games=games)

@app.get("/admin/analytics/summary")
@login_required
@admin_required()
def admin_analytics_summary():
    start, end = _parse_date_params()
    game_id, mod_id = _parse_filters()

    where = ["DATE(ts) BETWEEN %s AND %s"]
    params = [start, end]
    if game_id: where.append("COALESCE(game_id, 0) = %s"); params.append(game_id)
    if mod_id:  where.append("COALESCE(mod_id, 0) = %s");   params.append(mod_id)
    where_sql = " AND ".join(where)

    sql = f"""
      SELECT
        COUNT(DISTINCT DATE(ts), COALESCE(user_id, CONCAT('ip:', ip_hash))) AS dau,
        SUM(type='view')       AS views,
        SUM(type='download')   AS downloads,
        SUM(type='signup')     AS signups,
        SUM(type='upload')     AS uploads
      FROM analytics_events
      WHERE {where_sql}
    """

    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute(sql, params)
    row = cur.fetchone() or {}
    cur.close(); conn.close()

    views = int(row.get("views") or 0)
    dls   = int(row.get("downloads") or 0)
    ctr   = (dls / views) if views else 0.0

    return jsonify({
        "dau": int(row.get("dau") or 0),
        "views": views,
        "downloads": dls,
        "ctr": ctr,
        "signups": int(row.get("signups") or 0),
        "uploads": int(row.get("uploads") or 0),
    })

@app.get("/admin/analytics/timeseries")
@login_required
@admin_required()
def admin_analytics_timeseries():
    start, end = _parse_date_params()
    game_id, mod_id = _parse_filters()

    where = ["DATE(ts) BETWEEN %s AND %s"]
    params = [start, end]
    if game_id: where.append("COALESCE(game_id, 0) = %s"); params.append(game_id)
    if mod_id:  where.append("COALESCE(mod_id, 0) = %s");   params.append(mod_id)
    where_sql = " AND ".join(where)

    sql = f"""
      SELECT
        DATE(ts) AS day,
        SUM(type='view')     AS views,
        SUM(type='download') AS downloads
      FROM analytics_events
      WHERE {where_sql}
      GROUP BY DATE(ts)
      ORDER BY day
    """

    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute(sql, params)
    rows = cur.fetchall()
    cur.close(); conn.close()
    return jsonify(rows)

@app.get("/admin/analytics/top-mods")
@login_required
@admin_required()
def admin_analytics_top_mods():
    start, end = _parse_date_params()
    game_id, mod_id = _parse_filters()

    where = ["DATE(ae.ts) BETWEEN %s AND %s"]
    params = [start, end]
    if game_id: where.append("COALESCE(ae.game_id, 0) = %s"); params.append(game_id)
    # If mod_id is set, this query will just return that mod’s row; that’s fine.
    if mod_id:  where.append("COALESCE(ae.mod_id, 0) = %s");   params.append(mod_id)
    where_sql = " AND ".join(where)

    sql = f"""
      SELECT
        ae.mod_id,
        m.title,
        SUM(ae.type='view')     AS views,
        SUM(ae.type='download') AS downloads,
        CASE WHEN SUM(ae.type='view')=0 THEN 0
             ELSE SUM(ae.type='download')/SUM(ae.type='view')
        END AS ctr
      FROM analytics_events ae
      JOIN mods m ON m.id = ae.mod_id
      WHERE {where_sql} AND ae.mod_id IS NOT NULL
      GROUP BY ae.mod_id
      ORDER BY downloads DESC
      LIMIT 25
    """

    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute(sql, params)
    rows = cur.fetchall()
    cur.close(); conn.close()
    return jsonify(rows)

@app.get("/admin/analytics/referrers")
@login_required
@admin_required()
def admin_analytics_referrers():
    start, end = _parse_date_params()
    game_id, mod_id = _parse_filters()

    where = ["DATE(ts) BETWEEN %s AND %s", "type='download'"]
    params = [start, end]
    if game_id: where.append("COALESCE(game_id, 0) = %s"); params.append(game_id)
    if mod_id:  where.append("COALESCE(mod_id, 0) = %s");   params.append(mod_id)
    where_sql = " AND ".join(where)

    sql = f"""
      SELECT
        NULLIF(ref_host,'') AS host,
        COUNT(*) AS downloads
      FROM analytics_events
      WHERE {where_sql}
      GROUP BY NULLIF(ref_host,'')
      ORDER BY downloads DESC
      LIMIT 25
    """

    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute(sql, params)
    rows = cur.fetchall()
    cur.close(); conn.close()
    return jsonify(rows)

if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0")