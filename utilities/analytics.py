# utilities/analytics.py
from __future__ import annotations
import json, os, re
from datetime import datetime
from flask import request, current_app
from db import get_db_connection

SALT = os.environ.get("ANALYTICS_SALT", "CHANGE_ME_SALT").encode("utf-8")
if os.getenv("APP_ENV", "production").lower() == "production" and SALT in (b"", b"CHANGE_ME_SALT"):
    raise RuntimeError("Set ANALYTICS_SALT before starting LeafMods in production.")


def _h(s: str | None):
    if not s:
        return None
    # local import keeps top-level import small
    import hashlib as _hashlib
    return _hashlib.sha256(SALT + s.encode("utf-8")).digest()


def track(event_type: str, *, user_id=None, mod_id=None, game_id=None, extra=None) -> None:
    """Best-effort, non-blocking analytics insert."""
    try:
        ua = (request.headers.get("User-Agent") or "")[:300]
        ip = (request.headers.get("X-Forwarded-For") or request.remote_addr or "")[:100]
        ref = request.referrer or None
        if ref:
            ref = re.sub(r"\?.*$", "", ref)[:500]

        raw_sid = request.cookies.get(current_app.config.get("SESSION_COOKIE_NAME", "session")) or ""
        sid_hash = _h(raw_sid) if raw_sid else None

        row = (
            datetime.utcnow(),
            event_type,
            user_id,
            sid_hash,
            mod_id,
            game_id,
            ref,
            _h(ua),
            _h(ip),
            json.dumps(extra or {}),
        )

        with get_db_connection() as cn, cn.cursor(dictionary=True) as cur:
            cur.execute(
                """
                INSERT INTO analytics_events
                    (ts, `type`, user_id, sid_hash, mod_id, game_id, ref_host, ua_hash, ip_hash, extra)
                VALUES
                    (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                row,
            )
            cn.commit()
    except (MySQLError, Exception):
        # swallow errors; analytics should never break requests
        pass
