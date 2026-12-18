import hashlib
import os
import time
from pathlib import Path
from threading import Lock

from flask import current_app, flash, Flask, redirect, request, url_for
from flask_login import current_user
from flask_wtf.csrf import CSRFError
from werkzeug.middleware.proxy_fix import ProxyFix

from .config import BASE_DIR, configure_app, load_environment
from .extensions import bcrypt, csrf, limiter, login_manager


def create_app():
    load_environment()
    app = Flask(
        "app",
        root_path=str(BASE_DIR),
        template_folder=str(BASE_DIR / "templates"),
        static_folder=str(BASE_DIR / "static"),
    )
    configure_app(app)

    from admin.analytics_bp import analytics_bp
    from autofastdl import bp as autofastdl_bp
    from routes.analytics_beacon import beacon_bp
    from .blueprints.account import bp as account_bp
    from .blueprints.admin import bp as admin_bp
    from .blueprints.auth import bp as auth_bp
    from .blueprints.mods import bp as mods_bp
    from .blueprints.oauth import bp as oauth_bp
    from .blueprints.oauth import register_oauth
    from .blueprints.search import bp as search_bp
    from .blueprints.social import bp as social_bp
    from .blueprints.verify import bp as verify_bp
    from .utils import slugify

    app.register_blueprint(analytics_bp)
    app.register_blueprint(beacon_bp)
    app.register_blueprint(autofastdl_bp)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1, x_prefix=1)
    app.jinja_env.globals.update(
        RECAPTCHA_ENABLED=app.config.get("RECAPTCHA_ENABLED", True),
        RECAPTCHA_SITE_KEY=app.config.get("RECAPTCHA_SITE_KEY", ""),
    )
    app.jinja_env.filters["slugify"] = slugify

    limiter.init_app(app)
    app.config.update(
        WTF_CSRF_ENABLED=True,
        WTF_CSRF_FIELD_NAME="csrf_token",
        WTF_CSRF_METHODS=["POST", "PUT", "PATCH", "DELETE"],
        BUILD_VERSION=str(int(time.time())),
    )
    csrf.init_app(app)
    csrf.exempt(beacon_bp)
    bcrypt.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"

    app.register_blueprint(search_bp)
    app.register_blueprint(account_bp)
    app.register_blueprint(social_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(oauth_bp)
    app.register_blueprint(verify_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(mods_bp)
    register_oauth(app)

    app.before_request(_debug_auth_cookies)
    app.before_request(_log_posts)
    app.register_error_handler(CSRFError, handle_csrf_error)
    app.register_error_handler(413, too_large)
    app.after_request(add_header)
    register_asset_hooks(app)
    return app


def _debug_auth_cookies():
    if request.endpoint in {"auth.login", "auth.register"} and request.method in {"GET", "POST"}:
        current_app.logger.info(
            f"🍪 session cookie present? {'session' in request.cookies} "
            f"scheme={request.scheme} host={request.host} "
            f"SESSION_COOKIE_DOMAIN={current_app.config.get('SESSION_COOKIE_DOMAIN')}"
        )


def handle_csrf_error(e):
    current_app.logger.warning(
        f"❌ CSRF failed: {e.description} | method={request.method} "
        f"path={request.path} endpoint={request.endpoint} "
        f"form_keys={list(request.form.keys())}"
    )
    flash("Security check failed (CSRF). Refresh and try again.", "danger")
    return redirect(request.referrer or url_for("mods.home")), 303


def _log_posts():
    if request.method != "GET":
        current_app.logger.info(
            f"➡️ {request.method} {request.path} endpoint={request.endpoint} "
            f"auth={getattr(current_user,'is_authenticated',False)}"
        )


def too_large(e):
    return "File is too large", 413


def add_header(response):
    if request.endpoint in {"auth.login", "auth.register", "verify.verify_sent"}:
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
    elif "static" in request.path:
        response.headers["Cache-Control"] = "public, max-age=604800"
    return response


def ensure_mods_storage(app):
    mods_dir = os.path.join(app.static_folder, "mods")
    if os.path.islink(mods_dir):
        return
    os.makedirs(mods_dir, exist_ok=True)
    app.logger.warning("Created local static/mods directory.")


def _hash_file(p: Path):
    h = hashlib.md5()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()[:10]

def build_asset_map(app, asset_hash):
    static_dir = Path(app.static_folder)
    if not static_dir.exists():
        return
    for p in static_dir.rglob("*.*"):
        if p.is_file():
            rel = str(p.relative_to(static_dir)).replace("\\", "/")
            asset_hash[rel] = _hash_file(p)


def register_asset_hooks(app):
    asset_hash = {}
    recaptcha_site_key = os.getenv("RECAPTCHA_SITE_KEY", "")
    initialized = False
    lock = Lock()

    @app.context_processor
    def inject_asset_url():
        def asset_url(path):
            v = asset_hash.get(path, "")
            return url_for("static", filename=path, v=v) if v else url_for("static", filename=path)
        return {"asset_url": asset_url}

    @app.context_processor
    def inject_keys():
        return {"RECAPTCHA_SITE_KEY": recaptcha_site_key}

    @app.before_request
    def _startup_once():
        nonlocal initialized
        if not initialized:
            with lock:
                if not initialized:
                    ensure_mods_storage(app)
                    build_asset_map(app, asset_hash)
                    initialized = True

    # ---------------------------
