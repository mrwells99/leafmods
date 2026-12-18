from flask import request, abort
from flask_login import current_user
import re
import unicodedata
from urllib.parse import urlparse


SUPPORTED_DOMAINS = ["ko-fi.com", "patreon.com", "buymeacoffee.com", "gumroad.com", "paypal.me", "paypal.com"]
_slug_re = re.compile(r"[^a-z0-9]+")


def _wants_json():
    # Treat fetch/XHR or JSON-preferring clients as API calls
    return (
        request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or request.is_json
        or request.accept_mimetypes.best == "application/json"
    )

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

def slugify(text: str) -> str:
    if not text:
        return "mod"
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = _slug_re.sub("-", text.lower()).strip("-")
    text = re.sub(r"-{2,}", "-", text)
    return text or "mod"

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

def admin_required(func):
    from functools import wraps
    @wraps(func)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated or not getattr(current_user, "is_admin", False):
            abort(403)
        return func(*args, **kwargs)
    return wrapper
