"""SQLite connection configuration for Finova."""

import os
import sqlite3
from pathlib import Path


_DEFAULT_DATABASE_PATH = Path(__file__).resolve().parent / "finova.db"
_configured_database_path = os.getenv("FINOVA_DATABASE_PATH")
if _configured_database_path:
    configured_path = Path(_configured_database_path).expanduser()
    DATABASE_PATH = (
        configured_path.resolve()
        if configured_path.is_absolute()
        else (_DEFAULT_DATABASE_PATH.parent.parent / configured_path).resolve()
    )
else:
    DATABASE_PATH = _DEFAULT_DATABASE_PATH


def get_connection() -> sqlite3.Connection:
    """Open a row-based connection to Finova's local SQLite database."""
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection