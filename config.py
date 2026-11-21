import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

# Read private settings from the .env file
load_dotenv(os.path.join(BASE_DIR, ".env"))

# Old local database (still used if DATABASE_URL is not set)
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


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY")

    if not SECRET_KEY:
        raise RuntimeError(
            "SECRET_KEY is missing. Create a .env file in the DocuVault "
            "folder and add a line: SECRET_KEY=your_long_random_text"
        )

    SQLALCHEMY_DATABASE_URI = _database_uri()
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
    MAX_CONTENT_LENGTH = 10 * 1024 * 1024  # 10 MB

    # Safer login cookies
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"