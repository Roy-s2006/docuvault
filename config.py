import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

# Read private settings from the .env file (only exists on your computer)
load_dotenv(os.path.join(BASE_DIR, ".env"))

# Old local database (used only if DATABASE_URL is not set)
DB_PATH = Path(BASE_DIR) / "instance" / "docuvault.db"


def _database_uri():
    url = os.environ.get("DATABASE_URL", "").strip()

    if url:
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://"):]
        if url.startswith("postgresql://"):
            url = "postgresql+psycopg://" + url[len("postgresql://"):]
        return url

    return "sqlite:///" + DB_PATH.as_posix()


_DB_URI = _database_uri()

_ENGINE_OPTIONS = {"pool_pre_ping": True}

if _DB_URI.startswith("postgresql"):
    # Keep the number of online connections small (free plan)
    _ENGINE_OPTIONS.update(
        {"pool_size": 3, "max_overflow": 2, "pool_recycle": 300}
    )


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY")

    if not SECRET_KEY:
        raise RuntimeError(
            "SECRET_KEY is missing. Create a .env file in the DocuVault "
            "folder and add a line: SECRET_KEY=your_long_random_text"
        )

    SQLALCHEMY_DATABASE_URI = _DB_URI
    SQLALCHEMY_ENGINE_OPTIONS = _ENGINE_OPTIONS
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
    MAX_CONTENT_LENGTH = 10 * 1024 * 1024  # 10 MB

    # Safer login cookies
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    # Only send the login cookie over HTTPS when running online
    SESSION_COOKIE_SECURE = os.environ.get("PRODUCTION") == "1"