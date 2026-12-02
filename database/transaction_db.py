"""Validated, parameterized transaction persistence and analytics queries."""

import uuid
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any

from database.audit_db import insert_audit_event
from database.db_connection import get_connection
from utils.auth import get_authenticated_user, require_role


CURRENCY_MINOR_UNITS = {
    "USD": 2,
    "EUR": 2,
    "GBP": 2,
    "CAD": 2,
    "AUD": 2,
    "JPY": 0,
    "KWD": 3,
}
TRANSACTION_TYPES = (
    "Card Payment",
    "Transfer",
    "Deposit",
    "Withdrawal",
    "Direct Debit",
    "Fee",
    "Refund",
)
TRANSACTION_STATUSES = ("Pending", "Completed", "Failed", "Reversed")
MAX_AMOUNT_MINOR_UNITS = 9_223_372_036_854_775_807


@dataclass(frozen=True)
class TransactionFilters:
    customer_id: str | None = None
    transaction_type: str | None = None
    status: str | None = None
    start_date: date | None = None
    end_date: date | None = None


def validate_transaction(
    customer_id: str,
    transaction_type: str,
    amount: str,
    currency: str,
    transaction_date: datetime,
    description: str,
    status: str,
) -> tuple[dict[str, Any] | None, str | None]:
    """Validate form values and convert money to exact integer minor units."""
    normalized_customer_id = customer_id.strip()
    normalized_currency = currency.strip().upper()
    normalized_description = description.strip()
    normalized_amount = amount.strip()

    if not normalized_customer_id:
        return None, "Select a customer for this transaction."
    if transaction_type not in TRANSACTION_TYPES:
        return None, "Choose a valid transaction type."
    if status not in TRANSACTION_STATUSES:
        return None, "Choose a valid transaction status."
    if normalized_currency not in CURRENCY_MINOR_UNITS:
        return None, "Choose one of the supported currencies."
    if (
        not normalized_amount
        or len(normalized_amount) > 24
        or not normalized_amount.replace(".", "", 1).isdigit()
    ):
        return None, "Enter a positive amount using digits and an optional decimal point."

    amount_value = Decimal(normalized_amount)
    if not amount_value.is_finite() or amount_value <= 0:
        return None, "The transaction amount must be greater than zero."
    minor_units = amount_value.scaleb(CURRENCY_MINOR_UNITS[normalized_currency])
    if minor_units != minor_units.to_integral_value():
        return (
            None,
            f"{normalized_currency} supports at most "
            f"{CURRENCY_MINOR_UNITS[normalized_currency]} decimal places.",
        )
    amount_minor_units = int(minor_units)
    if amount_minor_units > MAX_AMOUNT_MINOR_UNITS:
        return None, "The transaction amount exceeds SQLite's supported limit."
    if len(normalized_description) > 500:
        return None, "The description must be 500 characters or fewer."
    if (
        not isinstance(transaction_date, datetime)
        or transaction_date.tzinfo is None
        or transaction_date.utcoffset() is None
    ):
        return None, "Choose a transaction date and time."

    normalized_date = transaction_date.astimezone(timezone.utc).replace(microsecond=0)
    return {
        "customer_id": normalized_customer_id,
        "transaction_type": transaction_type,
        "amount_minor_units": amount_minor_units,
        "currency": normalized_currency,
        "transaction_date": normalized_date.isoformat(timespec="seconds"),
        "description": normalized_description,
        "status": status,
    }, None


def create_transaction(transaction: dict[str, Any]) -> str:
    """Insert a validated transaction and return its generated ID."""
    require_role("Analyst", "Admin")
    transaction_id = f"TXN-{uuid.uuid4().hex[:12].upper()}"
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    user = get_authenticated_user()
    if user is None:
        raise PermissionError("An authenticated user is required for this change.")
    with closing(get_connection()) as connection, connection:
        connection.execute(
            """
            INSERT INTO transactions (
                transaction_id, customer_id, transaction_type, amount_minor_units,
                currency, transaction_date, description, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                transaction_id,
                transaction["customer_id"],
                transaction["transaction_type"],
                transaction["amount_minor_units"],
                transaction["currency"],
                transaction["transaction_date"],
                transaction["description"],
                transaction["status"],
                created_at,
            ),
        )
        insert_audit_event(
            connection,
            user.username,
            user.role,
            "Create transaction",
            transaction_id,
            "Transaction recorded",
        )
    return transaction_id


def _build_filter_clause(
    filters: TransactionFilters,
) -> tuple[str, list[Any]]:
    conditions: list[str] = []
    parameters: list[Any] = []

    if filters.customer_id:
        conditions.append("t.customer_id = ?")
        parameters.append(filters.customer_id)
    if filters.transaction_type:
        if filters.transaction_type not in TRANSACTION_TYPES:
            raise ValueError("Invalid transaction type filter.")
        conditions.append("t.transaction_type = ?")
        parameters.append(filters.transaction_type)
    if filters.status:
        if filters.status not in TRANSACTION_STATUSES:
            raise ValueError("Invalid transaction status filter.")
        conditions.append("t.status = ?")
        parameters.append(filters.status)
    if filters.start_date and filters.end_date and filters.start_date > filters.end_date:
        raise ValueError("The start date must be on or before the end date.")
    if filters.start_date:
        start = datetime.combine(
            filters.start_date, time.min, tzinfo=timezone.utc
        ).isoformat(timespec="seconds")
        conditions.append("t.transaction_date >= ?")
        parameters.append(start)
    if filters.end_date:
        end_exclusive = datetime.combine(
            filters.end_date + timedelta(days=1),
            time.min,
            tzinfo=timezone.utc,
        ).isoformat(timespec="seconds")
        conditions.append("t.transaction_date < ?")
        parameters.append(end_exclusive)

    return (" WHERE " + " AND ".join(conditions) if conditions else ""), parameters


def get_transactions(
    filters: TransactionFilters = TransactionFilters(),
) -> list[dict[str, Any]]:
    """Return transaction records joined to their registered customer names."""
    where_clause, parameters = _build_filter_clause(filters)
    query = """
        SELECT t.transaction_id, t.customer_id, c.full_name AS customer_name,
               t.transaction_type, t.amount_minor_units, t.currency,
               t.transaction_date, t.description, t.status, t.created_at
        FROM transactions AS t
        JOIN customers AS c ON c.customer_id = t.customer_id
    """ + where_clause + " ORDER BY t.transaction_date DESC, t.transaction_id"
    with closing(get_connection()) as connection:
        rows = connection.execute(query, parameters).fetchall()
    return [dict(row) for row in rows]


def get_transaction_summary(
    filters: TransactionFilters = TransactionFilters(),
) -> dict[str, int]:
    """Return count-based KPIs without summing amounts across currencies."""
    where_clause, parameters = _build_filter_clause(filters)
    query = """
        SELECT COUNT(*) AS total_transactions,
               COALESCE(SUM(CASE WHEN t.status = 'Completed' THEN 1 ELSE 0 END), 0)
                   AS completed_transactions,
               COALESCE(SUM(CASE WHEN t.status = 'Pending' THEN 1 ELSE 0 END), 0)
                   AS pending_transactions,
               COUNT(DISTINCT t.customer_id) AS unique_customers
        FROM transactions AS t
    """ + where_clause
    with closing(get_connection()) as connection:
        row = connection.execute(query, parameters).fetchone()
    return {key: int(value) for key, value in dict(row).items()}


def get_monthly_transaction_counts(
    filters: TransactionFilters = TransactionFilters(),
) -> list[dict[str, Any]]:
    """Return transaction counts grouped by their stored UTC calendar month."""
    where_clause, parameters = _build_filter_clause(filters)
    query = """
        SELECT substr(t.transaction_date, 1, 7) AS month,
               COUNT(*) AS transaction_count
        FROM transactions AS t
    """ + where_clause + """
        GROUP BY substr(t.transaction_date, 1, 7)
        ORDER BY month
    """
    with closing(get_connection()) as connection:
        rows = connection.execute(query, parameters).fetchall()
    return [dict(row) for row in rows]


def get_transaction_type_counts(
    filters: TransactionFilters = TransactionFilters(),
) -> list[dict[str, Any]]:
    """Return transaction counts grouped by transaction type."""
    where_clause, parameters = _build_filter_clause(filters)
    query = """
        SELECT t.transaction_type, COUNT(*) AS transaction_count
        FROM transactions AS t
    """ + where_clause + """
        GROUP BY t.transaction_type
        ORDER BY transaction_count DESC, t.transaction_type
    """
    with closing(get_connection()) as connection:
        rows = connection.execute(query, parameters).fetchall()
    return [dict(row) for row in rows]


def get_customer_transaction_readiness() -> dict[str, Any]:
    """Return aggregate-only transaction coverage for segmentation planning."""
    with closing(get_connection()) as connection:
        activity = connection.execute(
            """
            WITH customer_activity AS (
                SELECT c.customer_id, COUNT(t.transaction_id) AS transaction_count
                FROM customers AS c
                LEFT JOIN transactions AS t ON t.customer_id = c.customer_id
                GROUP BY c.customer_id
            )
            SELECT COUNT(*) AS total_customers,
                   COALESCE(SUM(transaction_count), 0) AS total_transactions,
                   COALESCE(SUM(CASE WHEN transaction_count > 0 THEN 1 ELSE 0 END), 0)
                       AS customers_with_transactions,
                   COALESCE(SUM(CASE WHEN transaction_count = 0 THEN 1 ELSE 0 END), 0)
                       AS customers_without_transactions,
                   MIN(CASE WHEN transaction_count > 0 THEN transaction_count END)
                       AS minimum_transactions_per_active_customer,
                   AVG(CASE WHEN transaction_count > 0 THEN transaction_count END)
                       AS average_transactions_per_active_customer,
                   MAX(transaction_count) AS maximum_transactions_per_customer
            FROM customer_activity
            """
        ).fetchone()
        currency_counts = connection.execute(
            """
            SELECT currency, COUNT(*) AS transaction_count
            FROM transactions
            GROUP BY currency
            ORDER BY currency
            """
        ).fetchall()
        type_counts = connection.execute(
            """
            SELECT transaction_type, COUNT(*) AS transaction_count
            FROM transactions
            GROUP BY transaction_type
            ORDER BY transaction_type
            """
        ).fetchall()
        date_span = connection.execute(
            """
            SELECT MIN(transaction_date) AS first_transaction_date,
                   MAX(transaction_date) AS last_transaction_date
            FROM transactions
            """
        ).fetchone()

    return {
        "total_customers": int(activity["total_customers"] or 0),
        "total_transactions": int(activity["total_transactions"] or 0),
        "customers_with_transactions": int(
            activity["customers_with_transactions"] or 0
        ),
        "customers_without_transactions": int(
            activity["customers_without_transactions"] or 0
        ),
        "minimum_transactions_per_active_customer": (
            int(activity["minimum_transactions_per_active_customer"])
            if activity["minimum_transactions_per_active_customer"] is not None
            else None
        ),
        "average_transactions_per_active_customer": (
            float(activity["average_transactions_per_active_customer"])
            if activity["average_transactions_per_active_customer"] is not None
            else None
        ),
        "maximum_transactions_per_customer": (
            int(activity["maximum_transactions_per_customer"])
            if activity["maximum_transactions_per_customer"] is not None
            else 0
        ),
        "currency_counts": [dict(row) for row in currency_counts],
        "transaction_type_counts": [dict(row) for row in type_counts],
        "first_transaction_date": date_span["first_transaction_date"],
        "last_transaction_date": date_span["last_transaction_date"],
    }


def get_customer_segmentation_activity() -> list[dict[str, Any]]:
    """Return completed-transaction aggregates without customer contact details."""
    query = """
        SELECT c.customer_id,
               t.currency,
               t.transaction_type,
               COUNT(t.transaction_id) AS transaction_count,
               COALESCE(SUM(t.amount_minor_units), 0) AS total_amount_minor_units,
               MAX(t.transaction_date) AS last_transaction_date
        FROM customers AS c
        LEFT JOIN transactions AS t
          ON t.customer_id = c.customer_id
         AND t.status = 'Completed'
        GROUP BY c.customer_id, t.currency, t.transaction_type
        ORDER BY c.customer_id, t.currency, t.transaction_type
    """
    with closing(get_connection()) as connection:
        rows = connection.execute(query).fetchall()
    return [dict(row) for row in rows]


def get_recommendation_customer_ids() -> list[str]:
    """Return customer IDs only for the recommendation customer selector."""
    with closing(get_connection()) as connection:
        rows = connection.execute(
            "SELECT customer_id FROM customers ORDER BY customer_id"
        ).fetchall()
    return [str(row["customer_id"]) for row in rows]


def get_customer_recommendation_activity(
    customer_id: str,
) -> list[dict[str, Any]]:
    """Return completed transaction counts by type for one registered customer."""
    normalized_customer_id = customer_id.strip() if isinstance(customer_id, str) else ""
    if not normalized_customer_id or len(normalized_customer_id) > 100:
        raise ValueError("Select a valid customer.")

    query = """
        SELECT t.transaction_type,
               COUNT(t.transaction_id) AS transaction_count
        FROM customers AS c
        LEFT JOIN transactions AS t
          ON t.customer_id = c.customer_id
         AND t.status = 'Completed'
        WHERE c.customer_id = ?
        GROUP BY c.customer_id, t.transaction_type
        ORDER BY t.transaction_type
    """
    with closing(get_connection()) as connection:
        rows = connection.execute(query, (normalized_customer_id,)).fetchall()
    return [dict(row) for row in rows]


def get_business_insight_activity() -> dict[str, Any]:
    """Return aggregate business-activity summaries without exposing customer records."""
    with closing(get_connection()) as connection:
        summary = connection.execute(
            """
            SELECT COUNT(*) AS transaction_count,
                   COALESCE(SUM(CASE WHEN status = 'Completed' THEN 1 ELSE 0 END), 0)
                       AS completed_count,
                   COALESCE(SUM(CASE WHEN status = 'Failed' THEN 1 ELSE 0 END), 0)
                       AS failed_count,
                   COALESCE(SUM(CASE WHEN status = 'Pending' THEN 1 ELSE 0 END), 0)
                       AS pending_count,
                   COALESCE(SUM(CASE WHEN status = 'Reversed' THEN 1 ELSE 0 END), 0)
                       AS reversed_count,
                   COUNT(DISTINCT customer_id) AS active_customer_count
            FROM transactions
            """
        ).fetchone()
        status_counts = connection.execute(
            """
            SELECT status, COUNT(*) AS transaction_count
            FROM transactions
            GROUP BY status
            ORDER BY transaction_count DESC, status
            """
        ).fetchall()
        currency_counts = connection.execute(
            """
            SELECT currency, COUNT(*) AS transaction_count
            FROM transactions
            GROUP BY currency
            ORDER BY transaction_count DESC, currency
            """
        ).fetchall()
        type_counts = connection.execute(
            """
            SELECT transaction_type, COUNT(*) AS transaction_count
            FROM transactions
            GROUP BY transaction_type
            ORDER BY transaction_count DESC, transaction_type
            """
        ).fetchall()
        monthly_counts = connection.execute(
            """
            SELECT substr(transaction_date, 1, 7) AS month,
                   COUNT(*) AS transaction_count
            FROM transactions
            GROUP BY substr(transaction_date, 1, 7)
            ORDER BY month
            """
        ).fetchall()

    return {
        "summary": {key: int(value) for key, value in dict(summary).items()},
        "status_counts": [dict(row) for row in status_counts],
        "currency_counts": [dict(row) for row in currency_counts],
        "type_counts": [dict(row) for row in type_counts],
        "monthly_counts": [dict(row) for row in monthly_counts],
    }


def get_customer_churn_activity() -> list[dict[str, Any]]:
    """Return status, recency, and recent-versus-earlier activity per customer."""
    query = """
        SELECT c.customer_id,
               COUNT(t.transaction_id) AS transaction_count,
               COALESCE(SUM(CASE WHEN t.status = 'Completed' THEN 1 ELSE 0 END), 0)
                   AS completed_count,
               COALESCE(SUM(CASE WHEN t.status = 'Failed' THEN 1 ELSE 0 END), 0)
                   AS failed_count,
               COALESCE(SUM(CASE WHEN t.status = 'Reversed' THEN 1 ELSE 0 END), 0)
                   AS reversed_count,
               COALESCE(SUM(CASE WHEN t.status = 'Pending' THEN 1 ELSE 0 END), 0)
                   AS pending_count,
               MAX(t.transaction_date) AS last_transaction_date,
               COALESCE(SUM(
                   CASE WHEN t.transaction_date >= ? THEN 1 ELSE 0 END
               ), 0) AS recent_activity_count,
               COALESCE(SUM(
                   CASE WHEN t.transaction_date < ? THEN 1 ELSE 0 END
               ), 0) AS earlier_activity_count
        FROM customers AS c
        LEFT JOIN transactions AS t ON t.customer_id = c.customer_id
        GROUP BY c.customer_id
        ORDER BY c.customer_id
    """
    now = datetime.now(timezone.utc)
    recent_threshold = (now - timedelta(days=90)).isoformat(timespec="seconds")
    with closing(get_connection()) as connection:
        rows = connection.execute(
            query,
            (recent_threshold, recent_threshold),
        ).fetchall()
    return [dict(row) for row in rows]