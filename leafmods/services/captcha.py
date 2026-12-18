from flask import request
import requests
import os
from flask import current_app
import json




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
