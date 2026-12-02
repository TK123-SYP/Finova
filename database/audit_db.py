"""Append-only application audit-event persistence."""

import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from typing import Any

from database.db_connection import get_connection


def insert_audit_event(
    connection: sqlite3.Connection,
    username: str,
    role: str,
    action: str,
    target: str,
    details: str = "",
) -> None:
    """Insert an audit event into the caller's transaction."""
    if not username or not role:
        raise ValueError("Audit events require an authenticated user and role.")
    if len(action) > 100 or len(target) > 200 or len(details) > 1000:
        raise ValueError("Audit event fields exceed their configured limits.")

    occurred_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    connection.execute(
        """
        INSERT INTO audit_events (
            occurred_at, username, role, action, target, outcome, details
        ) VALUES (?, ?, ?, ?, ?, 'Success', ?)
        """,
        (
            occurred_at,
            username[:100],
            role[:50],
            action,
            target,
            details,
        ),
    )


def record_audit_event(
    username: str,
    role: str,
    action: str,
    target: str,
    outcome: str = "Success",
    details: str = "",
) -> None:
    """Append an audit event; callers may not update or delete recorded events."""
    if outcome not in ("Success", "Failure"):
        raise ValueError("Audit outcome must be Success or Failure.")
    if len(action) > 100 or len(target) > 200 or len(details) > 1000:
        raise ValueError("Audit event fields exceed their configured limits.")

    with closing(get_connection()) as connection, connection:
        if outcome == "Success":
            insert_audit_event(connection, username, role, action, target, details)
        else:
            occurred_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            connection.execute(
                """
                INSERT INTO audit_events (
                    occurred_at, username, role, action, target, outcome, details
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    occurred_at,
                    username[:100],
                    role[:50],
                    action,
                    target,
                    outcome,
                    details,
                ),
            )


def get_audit_events(limit: int = 200) -> list[dict[str, Any]]:
    """Return recent audit events for administrator review."""
    if not isinstance(limit, int) or isinstance(limit, bool):
        raise ValueError("Audit event limit must be a whole number.")
    if not 1 <= limit <= 1000:
        raise ValueError("Audit event limit must be between 1 and 1000.")

    with closing(get_connection()) as connection:
        rows = connection.execute(
            """
            SELECT event_id, occurred_at, username, role, action,
                   target, outcome, details
            FROM audit_events
            ORDER BY event_id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]
