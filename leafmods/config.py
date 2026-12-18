import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent


def load_environment():
    server_env = Path("/etc/leafmods.env")
    load_dotenv(str(server_env if server_env.exists() else BASE_DIR / ".env"))


def configure_app(app):
    from config import DevelopmentConfig, ProductionConfig, StagingConfig

    env = os.getenv("APP_ENV", "production").lower()
    secret_key = os.getenv("SECRET_KEY", "dev_secret_change_me")
    if env == "production":
        if os.getenv("ANALYTICS_SALT", "CHANGE_ME_SALT") in ("", "CHANGE_ME_SALT"):
            raise RuntimeError("Set ANALYTICS_SALT before starting LeafMods in production.")
        if secret_key in ("", "dev_secret_change_me"):
            raise RuntimeError("Set SECRET_KEY before starting LeafMods in production.")

    if env in ("dev", "development", "local"):
        app.config.from_object(DevelopmentConfig)
    elif env in ("stage", "staging"):
        app.config.from_object(StagingConfig)
    else:
        app.config.from_object(ProductionConfig)
    app.secret_key = secret_key
