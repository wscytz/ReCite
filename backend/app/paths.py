"""Filesystem layout. Everything under DATA_DIR is rebuildable or re-uploadable.

READER_DATA_DIR overrides the data directory (tests point it at a temp dir).
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_DIR = BACKEND_DIR.parent

# The API and the worker are separate processes. Loading here, before any
# settings are read, gives both the same backend/.env defaults.
load_dotenv(BACKEND_DIR / ".env")


def _data_dir() -> Path:
    value = os.environ.get("READER_DATA_DIR", "").strip()
    if value:
        return Path(value).expanduser().resolve()
    return BACKEND_DIR / "data"


DATA_DIR = _data_dir()

# A packaged build keeps its configuration next to its data rather than in the
# read-only bundle; values there override backend/.env for both processes.
_data_env = DATA_DIR / ".env"
if _data_env.is_file():
    load_dotenv(_data_env, override=True)

DOCS_DIR = DATA_DIR / "docs"
DB_PATH = DATA_DIR / "app.db"
LANCEDB_DIR = DATA_DIR / "lancedb"
