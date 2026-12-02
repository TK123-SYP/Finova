"""Validated customer persistence operations."""

import re
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from typing import Any

from database.audit_db import insert_audit_event
from database.db_connection import get_connection
from utils.auth import get_authenticated_user, require_role


CUSTOMER_CATEGORIES = ("Retail", "Premium", "Business")
CUSTOMER_STATUSES = ("Active", "Inactive", "At Risk")


def _record_customer_audit(
    connection: sqlite3.Connection,
    action: str,
    customer_id: str,
    details: str,
) -> None:
    user = get_authenticated_user()
    if user is None:
        raise PermissionError("An authenticated user is required for this change.")
    insert_audit_event(
        connection,
        user.username,
        user.role,
        action,
        customer_id,
        details,
    )


def get_customers(
    search: str = "", category: str = "All", status: str = "All"
) -> list[dict[str, Any]]:
    """Return registered customers matching the requested directory filters."""
    conditions: list[str] = []
    parameters: list[str] = []
    if search.strip():
        conditions.append("(customer_id LIKE ? OR full_name LIKE ?)")
        search_term = f"%{search.strip()}%"
        parameters.extend((search_term, search_term))
    if category != "All":
        conditions.append("category = ?")
        parameters.append(category)
    if status != "All":
        conditions.append("status = ?")
        parameters.append(status)

    query = "SELECT * FROM customers"
    if conditions:
        query += " WHERE " + " AND ".join(conditions)
    query += " ORDER BY created_at DESC, full_name COLLATE NOCASE"
    with closing(get_connection()) as connection:
        rows = connection.execute(query, parameters).fetchall()
    return [dict(row) for row in rows]


def get_customer_profile_activity() -> list[dict[str, Any]]:
    """Return customer identity-free profiles together with transaction activity counts."""
    query = """
        SELECT c.customer_id, c.category, c.status,
               COUNT(t.transaction_id) AS transaction_count,
               COALESCE(SUM(CASE WHEN t.status = 'Completed' THEN 1 ELSE 0 END), 0)
                   AS completed_transaction_count,
               MAX(t.transaction_date) AS last_transaction_date
        FROM customers AS c
        LEFT JOIN transactions AS t ON t.customer_id = c.customer_id
        GROUP BY c.customer_id, c.category, c.status
        ORDER BY c.customer_id
    """
    with closing(get_connection()) as connection:
        rows = connection.execute(query).fetchall()
    return [dict(row) for row in rows]


def create_customer(customer: dict[str, str]) -> str:
    """Persist a validated customer and return its generated identifier."""
    require_role("Analyst", "Admin")
    customer_id = f"FIN-{uuid.uuid4().hex[:8].upper()}"
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with closing(get_connection()) as connection, connection:
        connection.execute(
            """
            INSERT INTO customers (
                customer_id, full_name, email, phone, category, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                customer_id,
                customer["full_name"],
                customer["email"],
                customer["phone"],
                customer["category"],
                customer["status"],
                now,
                now,
            ),
        )
        _record_customer_audit(
            connection,
            "Create customer",
            customer_id,
            "Customer profile created",
        )
    return customer_id


def update_customer(customer_id: str, customer: dict[str, str]) -> None:
    """Update an existing customer's editable profile fields."""
    require_role("Analyst", "Admin")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with closing(get_connection()) as connection, connection:
        cursor = connection.execute(
            """
            UPDATE customers
            SET full_name = ?, email = ?, phone = ?, category = ?, status = ?, updated_at = ?
            WHERE customer_id = ?
            """,
            (
                customer["full_name"],
                customer["email"],
                customer["phone"],
                customer["category"],
                customer["status"],
                now,
                customer_id,
            ),
        )
        if cursor.rowcount != 1:
            raise sqlite3.Error("The selected customer no longer exists.")
        _record_customer_audit(
            connection,
            "Update customer",
            customer_id,
            "Customer profile updated",
        )


def delete_customer(customer_id: str) -> None:
    """Delete one customer by identifier."""
    require_role("Admin")
    with closing(get_connection()) as connection, connection:
        cursor = connection.execute(
            "DELETE FROM customers WHERE customer_id = ?", (customer_id,)
        )
        if cursor.rowcount != 1:
            raise sqlite3.Error("The selected customer no longer exists.")
        _record_customer_audit(
            connection,
            "Delete customer",
            customer_id,
            "Customer profile deleted",
        )


def validate_customer(
    full_name: str, email: str, phone: str, category: str, status: str
) -> tuple[dict[str, str] | None, str | None]:
    """Normalize and validate profile fields before they reach SQLite."""
    name = full_name.strip()
    normalized_email = email.strip()
    normalized_phone = phone.strip()
    if not 2 <= len(name) <= 100:
        return None, "Enter a customer name between 2 and 100 characters."
    if len(normalized_email) > 254 or not re.fullmatch(
        r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized_email
    ):
        return None, "Enter a valid email address."
    if normalized_phone and not re.fullmatch(r"[0-9+() .-]{7,20}", normalized_phone):
        return None, "Enter a valid phone number (7-20 characters)."
    if category not in CUSTOMER_CATEGORIES or status not in CUSTOMER_STATUSES:
        return None, "Choose a valid customer category and status."
    return {
        "full_name": name,
        "email": normalized_email,
        "phone": normalized_phone,
        "category": category,
        "status": status,
    }, None