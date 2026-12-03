"""SQLite connection configuration for Finova."""

import os
import sqlite3
from pathlib import Path

import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError


_DEFAULT_DATABASE_PATH = Path(__file__).resolve().parent / "finova.db"


def _resolve_database_path() -> Path:
    configured_database_path = os.getenv("FINOVA_DATABASE_PATH", "").strip()
    if not configured_database_path:
        try:
            configured_database_path = st.secrets["database"]["path"]
        except (KeyError, StreamlitSecretNotFoundError):
            configured_database_path = None

    if configured_database_path is None:
        return _DEFAULT_DATABASE_PATH
    if not isinstance(configured_database_path, str):
        raise ValueError("The configured Finova database path must be a string.")

    configured_database_path = configured_database_path.strip()
    if not configured_database_path:
        return _DEFAULT_DATABASE_PATH

    configured_path = Path(configured_database_path).expanduser()
    if configured_path.is_absolute():
        return configured_path.resolve()

    return (_DEFAULT_DATABASE_PATH.parent.parent / configured_path).resolve()


DATABASE_PATH = _resolve_database_path()


def get_connection() -> sqlite3.Connection:
    """Open a row-based connection to Finova's configured SQLite database."""
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection