"""Filesystem layout and environment file loading.

``app.db`` holds user learning data (annotations, cards, review logs, boards,
podcast scripts and settings); ``docs/`` holds imported source copies. Only
``lancedb/`` and generated podcast audio are rebuildable caches.

``READER_DATA_DIR`` overrides the data directory (tests point it at a temp dir).
``READER_ENV_FILE`` points to an explicit ``.env`` file (the desktop shell sets
this to the application data directory's ``.env``).
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_DIR = BACKEND_DIR.parent


def _explicit_env_file() -> Path | None:
    value = os.environ.get("READER_ENV_FILE", "").strip()
    if not value:
        return None
    return Path(value).expanduser().resolve()


def _data_dir() -> Path:
    value = os.environ.get("READER_DATA_DIR", "").strip()
    if value:
        return Path(value).expanduser().resolve()
    return BACKEND_DIR / "data"


def load_env_files() -> None:
    """Load configured .env files without overriding process environment values.

    Precedence: process environment > READER_ENV_FILE > <DATA_DIR>/.env > backend/.env.
    """

    explicit = _explicit_env_file()
    if explicit is not None and explicit.is_file():
        load_dotenv(explicit, override=False)

    # If READER_DATA_DIR is already known, let <DATA_DIR>/.env win over repo defaults.
    if os.environ.get("READER_DATA_DIR", "").strip():
        data_env = _data_dir() / ".env"
        if data_env.is_file():
            load_dotenv(data_env, override=False)

    # Repository defaults for both API and Worker processes.
    load_dotenv(BACKEND_DIR / ".env", override=False)

    # If backend/.env set READER_DATA_DIR, pick up any <DATA_DIR>/.env too.
    data_env = _data_dir() / ".env"
    if data_env.is_file():
        load_dotenv(data_env, override=False)


def active_env_path() -> Path:
    """The primary .env file that applies to this process (for diagnostics)."""

    explicit = _explicit_env_file()
    if explicit is not None:
        return explicit
    data_env = DATA_DIR / ".env"
    if data_env.is_file():
        return data_env
    return BACKEND_DIR / ".env"


load_env_files()

DATA_DIR = _data_dir()
DOCS_DIR = DATA_DIR / "docs"
DB_PATH = DATA_DIR / "app.db"
LANCEDB_DIR = DATA_DIR / "lancedb"
