"""Initialize Finova's SQLite schema without replacing existing records."""

from contextlib import closing

from database.db_connection import get_connection


def initialize_database() -> None:
    """Create missing Finova tables and indexes without replacing existing data."""
    with closing(get_connection()) as connection, connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS customers (
                customer_id TEXT PRIMARY KEY,
                full_name TEXT NOT NULL,
                email TEXT NOT NULL COLLATE NOCASE UNIQUE,
                phone TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL CHECK (category IN ('Retail', 'Premium', 'Business')),
                status TEXT NOT NULL CHECK (status IN ('Active', 'Inactive', 'At Risk')),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS transactions (
                transaction_id TEXT PRIMARY KEY NOT NULL,
                customer_id TEXT NOT NULL,
                transaction_type TEXT NOT NULL CHECK (
                    transaction_type IN (
                        'Card Payment', 'Transfer', 'Deposit', 'Withdrawal',
                        'Direct Debit', 'Fee', 'Refund'
                    )
                ),
                amount_minor_units INTEGER NOT NULL CHECK (amount_minor_units > 0),
                currency TEXT NOT NULL CHECK (
                    currency IN ('USD', 'EUR', 'GBP', 'CAD', 'AUD', 'JPY', 'KWD')
                ),
                transaction_date TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '' CHECK (length(description) <= 500),
                status TEXT NOT NULL CHECK (
                    status IN ('Pending', 'Completed', 'Failed', 'Reversed')
                ),
                created_at TEXT NOT NULL,
                FOREIGN KEY (customer_id)
                    REFERENCES customers(customer_id)
                    ON UPDATE CASCADE
                    ON DELETE RESTRICT
            )
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_transactions_customer_date
            ON transactions(customer_id, transaction_date DESC)
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_transactions_date
            ON transactions(transaction_date)
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                occurred_at TEXT NOT NULL,
                username TEXT NOT NULL,
                role TEXT NOT NULL,
                action TEXT NOT NULL CHECK (length(action) <= 100),
                target TEXT NOT NULL CHECK (length(target) <= 200),
                outcome TEXT NOT NULL CHECK (outcome IN ('Success', 'Failure')),
                details TEXT NOT NULL DEFAULT '' CHECK (length(details) <= 1000)
            )
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_audit_events_occurred
            ON audit_events(occurred_at DESC)
            """
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS prevent_audit_event_updates
            BEFORE UPDATE ON audit_events
            BEGIN
                SELECT RAISE(ABORT, 'Audit events cannot be updated');
            END
            """
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS prevent_audit_event_deletes
            BEFORE DELETE ON audit_events
            BEGIN
                SELECT RAISE(ABORT, 'Audit events cannot be deleted');
            END
            """
        )
