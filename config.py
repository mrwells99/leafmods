# config.py
import os

class BaseConfig:
    SECRET_KEY = os.getenv("SECRET_KEY", "dev_secret_change_me")
    MAX_CONTENT_LENGTH = 200 * 1024 * 1024
    WTF_CSRF_FIELD_NAME = "csrf_token"

    # reCAPTCHA: default ON unless explicitly disabled
    RECAPTCHA_ENABLED = os.getenv("RECAPTCHA_ENABLED", "1") not in ("0", "false", "False", "")
    RECAPTCHA_SITE_KEY = os.getenv("RECAPTCHA_SITE_KEY", "")
    RECAPTCHA_SECRET_KEY = os.getenv("RECAPTCHA_SECRET_KEY", "")

    # Limiter/Proxy tuned elsewhere if you use them

class DevelopmentConfig(BaseConfig):
    DEBUG = True
    # localhost cookies: no domain, not secure
    SESSION_COOKIE_DOMAIN = None
    SESSION_COOKIE_SECURE = False
    SESSION_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_DOMAIN = None
    REMEMBER_COOKIE_SECURE = False
    REMEMBER_COOKIE_SAMESITE = "Lax"

    # Usually we keep captcha OFF locally
    RECAPTCHA_ENABLED = os.getenv("RECAPTCHA_ENABLED", "0") not in ("0","false","False","")

class StagingConfig(BaseConfig):
    DEBUG = True
    # Staging is typically HTTPS but on a subdomain/alt domain; let Flask infer domain
    SESSION_COOKIE_DOMAIN = None
    SESSION_COOKIE_SECURE = True
    SESSION_COOKIE_SAMESITE = "Lax"
    RECAPTCHA_ENABLED = False
    RECAPTCHA_SITE_KEY = ""
    RECAPTCHA_SECRET_KEY = ""

class ProductionConfig(BaseConfig):
    DEBUG = False
    SESSION_COOKIE_DOMAIN = None          # let Flask infer leafmods.com
    SESSION_COOKIE_SECURE = True
    SESSION_COOKIE_SAMESITE = "Lax"
    RECAPTCHA_ENABLED = True              # force ON in prod
