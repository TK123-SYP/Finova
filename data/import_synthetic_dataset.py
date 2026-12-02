"""Safely validate or import Finova's synthetic CSV dataset."""

import argparse
import csv
import json
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from database.customer_db import validate_customer  # noqa: E402
from database.db_connection import DATABASE_PATH  # noqa: E402
from database.transaction_db import (  # noqa: E402
    CURRENCY_MINOR_UNITS,
    validate_transaction,
)


CUSTOMERS_CSV = Path(__file__).resolve().parent / "synthetic_customers.csv"
TRANSACTIONS_CSV = Path(__file__).resolve().parent / "synthetic_transactions.csv"
CUSTOMER_FIELDS = (
    "customer_id",
    "full_name",
    "email",
    "phone",
    "category",
    "status",
    "created_at",
    "updated_at",
)
TRANSACTION_FIELDS = (
    "transaction_id",
    "customer_id",
    "transaction_type",
    "amount_minor_units",
    "currency",
    "transaction_date",
    "description",
    "status",
    "created_at",
)
CUSTOMER_ID_PATTERN = re.compile(r"SYN-CUST-[0-9]{6}")
TRANSACTION_ID_PATTERN = re.compile(r"SYN-TXN-[0-9]{8}")
MAX_AMOUNT_MINOR_UNITS = 9_223_372_036_854_775_807


class DatasetImportError(Exception):
    """A safe, user-facing dataset or target database error."""


def _new_summary(dry_run: bool) -> dict[str, Any]:
    return {
        "mode": "dry-run" if dry_run else "apply",
        "status": "validating",
        "customers": {
            "successfully_imported": 0,
            "would_import": 0,
            "skipped": 0,
            "rejected": 0,
        },
        "transactions": {
            "successfully_imported": 0,
            "would_import": 0,
            "skipped": 0,
            "rejected": 0,
        },
        "skipped_reason_counts": {},
        "reasons_for_rejection": [],
    }


def _reject(
    summary: dict[str, Any],
    record_type: str,
    row_number: int | None,
    record_id: str | None,
    reason: str,
) -> None:
    if record_type in ("customers", "transactions"):
        summary[record_type]["rejected"] += 1
    summary["reasons_for_rejection"].append(
        {
            "record_type": record_type,
            "row": row_number,
            "record_id": record_id,
            "reason": reason,
        }
    )


def _skip(summary: dict[str, Any], record_type: str, reason: str) -> None:
    summary[record_type]["skipped"] += 1
    reason_key = f"{record_type}: {reason}"
    counts = summary["skipped_reason_counts"]
    counts[reason_key] = counts.get(reason_key, 0) + 1


def _finalize_summary(summary: dict[str, Any]) -> dict[str, Any]:
    summary["records_successfully_imported"] = sum(
        summary[record_type]["successfully_imported"]
        for record_type in ("customers", "transactions")
    )
    summary["records_would_import"] = sum(
        summary[record_type]["would_import"]
        for record_type in ("customers", "transactions")
    )
    summary["records_skipped"] = sum(
        summary[record_type]["skipped"]
        for record_type in ("customers", "transactions")
    )
    summary["records_rejected"] = sum(
        summary[record_type]["rejected"]
        for record_type in ("customers", "transactions")
    )
    return summary


def _read_csv(
    path: Path,
    expected_fields: tuple[str, ...],
    record_type: str,
    summary: dict[str, Any],
) -> list[tuple[int, dict[str, str]]]:
    try:
        with path.open("r", newline="", encoding="utf-8-sig") as file:
            reader = csv.DictReader(file)
            if tuple(reader.fieldnames or ()) != expected_fields:
                _reject(
                    summary,
                    record_type,
                    1,
                    None,
                    "CSV columns do not match the expected Finova table fields.",
                )
                return []

            rows = []
            id_field = "customer_id" if record_type == "customers" else "transaction_id"
            for row_number, row in enumerate(reader, start=2):
                record_id = row.get(id_field)
                if None in row or any(value is None for value in row.values()):
                    _reject(
                        summary,
                        record_type,
                        row_number,
                        record_id,
                        "CSV row has missing or extra fields.",
                    )
                    continue
                rows.append((row_number, row))
    except OSError as error:
        raise DatasetImportError(
            f"Unable to read the {record_type[:-1]} CSV file."
        ) from error

    if not rows:
        _reject(summary, record_type, None, None, "CSV contains no usable records.")
    return rows


def _parse_utc_timestamp(value: str, label: str) -> tuple[datetime | None, str | None]:
    try:
        parsed = datetime.fromisoformat(value.strip())
    except (TypeError, ValueError):
        return None, f"{label} must be a valid ISO-8601 date and time."
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None, f"{label} must include a timezone."
    return parsed.astimezone(timezone.utc).replace(microsecond=0), None


def _timestamp_text(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


def _normalize_customer(
    raw: dict[str, str],
) -> tuple[dict[str, str] | None, str | None]:
    customer_id = raw["customer_id"].strip()
    if not CUSTOMER_ID_PATTERN.fullmatch(customer_id):
        return None, "Customer ID must use the SYN-CUST-###### format."

    validated, error = validate_customer(
        raw["full_name"],
        raw["email"],
        raw["phone"],
        raw["category"],
        raw["status"],
    )
    if error or validated is None:
        return None, error or "Customer details are invalid."
    if not validated["email"].casefold().endswith("@example.invalid"):
        return None, "Synthetic customer email must use the example.invalid domain."

    created_at, error = _parse_utc_timestamp(raw["created_at"], "Customer created_at")
    if error or created_at is None:
        return None, error
    updated_at, error = _parse_utc_timestamp(raw["updated_at"], "Customer updated_at")
    if error or updated_at is None:
        return None, error
    if updated_at < created_at:
        return None, "Customer updated_at cannot precede created_at."

    return {
        "customer_id": customer_id,
        **validated,
        "created_at": _timestamp_text(created_at),
        "updated_at": _timestamp_text(updated_at),
    }, None


def _amount_from_minor_units(amount_minor_units: int, currency: str) -> str:
    scale = CURRENCY_MINOR_UNITS[currency]
    if scale == 0:
        return str(amount_minor_units)
    divisor = 10**scale
    whole, fractional = divmod(amount_minor_units, divisor)
    return f"{whole}.{fractional:0{scale}d}"


def _normalize_transaction(
    raw: dict[str, str],
    available_customer_ids: set[str],
) -> tuple[dict[str, Any] | None, str | None]:
    transaction_id = raw["transaction_id"].strip()
    if not TRANSACTION_ID_PATTERN.fullmatch(transaction_id):
        return None, "Transaction ID must use the SYN-TXN-######## format."

    customer_id = raw["customer_id"].strip()
    if not CUSTOMER_ID_PATTERN.fullmatch(customer_id):
        return None, "Transaction customer ID must use the SYN-CUST-###### format."
    if customer_id not in available_customer_ids:
        return None, "Transaction references a customer not accepted from this dataset."

    raw_minor_units = raw["amount_minor_units"].strip()
    if not re.fullmatch(r"[0-9]+", raw_minor_units):
        return None, "Amount must be an integer number of currency minor units."
    if len(raw_minor_units) > 19:
        return None, "Transaction amount exceeds SQLite's supported limit."
    amount_minor_units = int(raw_minor_units)
    if not 0 < amount_minor_units <= MAX_AMOUNT_MINOR_UNITS:
        return None, "Transaction amount must be positive and within SQLite's limit."

    currency = raw["currency"].strip().upper()
    if currency not in CURRENCY_MINOR_UNITS:
        return None, "Choose one of the supported currencies."

    transaction_date, error = _parse_utc_timestamp(
        raw["transaction_date"], "Transaction date"
    )
    if error or transaction_date is None:
        return None, error
    created_at, error = _parse_utc_timestamp(
        raw["created_at"], "Transaction created_at"
    )
    if error or created_at is None:
        return None, error

    validated, error = validate_transaction(
        customer_id,
        raw["transaction_type"].strip(),
        _amount_from_minor_units(amount_minor_units, currency),
        currency,
        transaction_date,
        raw["description"],
        raw["status"].strip(),
    )
    if error or validated is None:
        return None, error or "Transaction details are invalid."
    if validated["amount_minor_units"] != amount_minor_units:
        return None, "Amount does not match the currency's minor-unit precision."

    return {
        "transaction_id": transaction_id,
        **validated,
        "created_at": _timestamp_text(created_at),
    }, None


def _connect_database(path: Path, dry_run: bool) -> sqlite3.Connection:
    resolved_path = path.expanduser().resolve()
    if not resolved_path.is_file():
        raise DatasetImportError(
            "Target database does not exist; the importer will not create a database."
        )
    access_mode = "ro" if dry_run else "rw"
    connection = sqlite3.connect(
        f"{resolved_path.as_uri()}?mode={access_mode}",
        uri=True,
        timeout=30,
        isolation_level=None,
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def _validate_schema(connection: sqlite3.Connection) -> None:
    required_fields = {
        "customers": CUSTOMER_FIELDS,
        "transactions": TRANSACTION_FIELDS,
    }
    for table, fields in required_fields.items():
        columns = {
            row["name"] for row in connection.execute(f"PRAGMA table_info({table})")
        }
        if not set(fields).issubset(columns):
            raise DatasetImportError(
                "Target database does not have the expected Finova schema."
            )

    customer_pk = [
        row["name"]
        for row in connection.execute("PRAGMA table_info(customers)")
        if row["pk"] == 1
    ]
    transaction_pk = [
        row["name"]
        for row in connection.execute("PRAGMA table_info(transactions)")
        if row["pk"] == 1
    ]
    if customer_pk != ["customer_id"] or transaction_pk != ["transaction_id"]:
        raise DatasetImportError(
            "Target database primary keys do not match the Finova schema."
        )


def _existing_customer(
    connection: sqlite3.Connection, customer_id: str
) -> dict[str, Any] | None:
    row = connection.execute(
        """
        SELECT customer_id, full_name, email, phone, category, status,
               created_at, updated_at
        FROM customers WHERE customer_id = ?
        """,
        (customer_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def _existing_customer_email(
    connection: sqlite3.Connection, email: str
) -> dict[str, Any] | None:
    row = connection.execute(
        """
        SELECT customer_id, full_name, email, phone, category, status,
               created_at, updated_at
        FROM customers WHERE email = ? COLLATE NOCASE
        """,
        (email,),
    ).fetchone()
    return dict(row) if row is not None else None


def _existing_transaction(
    connection: sqlite3.Connection, transaction_id: str
) -> dict[str, Any] | None:
    row = connection.execute(
        """
        SELECT transaction_id, customer_id, transaction_type, amount_minor_units,
               currency, transaction_date, description, status, created_at
        FROM transactions WHERE transaction_id = ?
        """,
        (transaction_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def _prepare_customers(
    connection: sqlite3.Connection,
    rows: list[tuple[int, dict[str, str]]],
    summary: dict[str, Any],
) -> tuple[list[dict[str, str]], set[str]]:
    pending = []
    available_ids: set[str] = set()
    seen_ids: dict[str, dict[str, str]] = {}
    seen_emails: dict[str, dict[str, str]] = {}

    for row_number, raw in rows:
        candidate, error = _normalize_customer(raw)
        if error or candidate is None:
            _reject(
                summary,
                "customers",
                row_number,
                raw.get("customer_id"),
                error or "Customer details are invalid.",
            )
            continue

        customer_id = candidate["customer_id"]
        email_key = candidate["email"].casefold()
        if customer_id in seen_ids:
            if seen_ids[customer_id] == candidate:
                _skip(summary, "customers", "duplicate source row.")
            else:
                _reject(
                    summary,
                    "customers",
                    row_number,
                    customer_id,
                    "Customer ID appears more than once with conflicting details.",
                )
            continue
        if email_key in seen_emails:
            if seen_emails[email_key] == candidate:
                _skip(summary, "customers", "duplicate source row.")
            else:
                _reject(
                    summary,
                    "customers",
                    row_number,
                    customer_id,
                    "Customer email appears more than once in the source data.",
                )
            continue

        seen_ids[customer_id] = candidate
        seen_emails[email_key] = candidate
        existing_id = _existing_customer(connection, customer_id)
        existing_email = _existing_customer_email(connection, candidate["email"])
        if existing_id is not None:
            if existing_id == candidate:
                available_ids.add(customer_id)
                _skip(summary, "customers", "matching customer is already present.")
            else:
                _reject(
                    summary,
                    "customers",
                    row_number,
                    customer_id,
                    "Customer ID already exists with different details; it was not changed.",
                )
            continue
        if existing_email is not None:
            _reject(
                summary,
                "customers",
                row_number,
                customer_id,
                "Customer email already belongs to a different database record.",
            )
            continue

        available_ids.add(customer_id)
        pending.append(candidate)

    return pending, available_ids


def _prepare_transactions(
    connection: sqlite3.Connection,
    rows: list[tuple[int, dict[str, str]]],
    available_customer_ids: set[str],
    summary: dict[str, Any],
) -> list[dict[str, Any]]:
    pending = []
    seen_ids: dict[str, dict[str, Any]] = {}

    for row_number, raw in rows:
        candidate, error = _normalize_transaction(raw, available_customer_ids)
        if error or candidate is None:
            _reject(
                summary,
                "transactions",
                row_number,
                raw.get("transaction_id"),
                error or "Transaction details are invalid.",
            )
            continue

        transaction_id = candidate["transaction_id"]
        if transaction_id in seen_ids:
            if seen_ids[transaction_id] == candidate:
                _skip(summary, "transactions", "duplicate source row.")
            else:
                _reject(
                    summary,
                    "transactions",
                    row_number,
                    transaction_id,
                    "Transaction ID appears more than once with conflicting details.",
                )
            continue
        seen_ids[transaction_id] = candidate

        existing = _existing_transaction(connection, transaction_id)
        if existing is not None:
            if existing == candidate:
                _skip(
                    summary,
                    "transactions",
                    "matching transaction is already present.",
                )
            else:
                _reject(
                    summary,
                    "transactions",
                    row_number,
                    transaction_id,
                    "Transaction ID already exists with different details; it was not changed.",
                )
            continue
        pending.append(candidate)

    return pending


def _rollback_summary_for_database_error(
    summary: dict[str, Any],
    pending_customers: list[dict[str, str]],
    pending_transactions: list[dict[str, Any]],
) -> None:
    summary["status"] = "rolled_back"
    summary["customers"]["rejected"] += len(pending_customers)
    summary["transactions"]["rejected"] += len(pending_transactions)
    summary["reasons_for_rejection"].append(
        {
            "record_type": "batch",
            "row": None,
            "record_id": None,
            "reason": (
                "The database rejected the batch. All pending customer and "
                "transaction inserts were rolled back."
            ),
            "affected_customers": len(pending_customers),
            "affected_transactions": len(pending_transactions),
        }
    )


def import_synthetic_dataset(
    customers_csv: Path = CUSTOMERS_CSV,
    transactions_csv: Path = TRANSACTIONS_CSV,
    database_path: Path = DATABASE_PATH,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Validate or atomically import synthetic customers and transactions."""
    summary = _new_summary(dry_run)
    try:
        customer_rows = _read_csv(
            Path(customers_csv), CUSTOMER_FIELDS, "customers", summary
        )
        transaction_rows = _read_csv(
            Path(transactions_csv), TRANSACTION_FIELDS, "transactions", summary
        )
    except DatasetImportError as error:
        summary["status"] = "failed"
        _reject(summary, "batch", None, None, str(error))
        return _finalize_summary(summary)

    connection = None
    pending_customers: list[dict[str, str]] = []
    pending_transactions: list[dict[str, Any]] = []
    try:
        connection = _connect_database(Path(database_path), dry_run)
        connection.execute("BEGIN" if dry_run else "BEGIN IMMEDIATE")
        _validate_schema(connection)

        pending_customers, available_customer_ids = _prepare_customers(
            connection, customer_rows, summary
        )
        pending_transactions = _prepare_transactions(
            connection,
            transaction_rows,
            available_customer_ids,
            summary,
        )
        summary["customers"]["would_import"] = len(pending_customers)
        summary["transactions"]["would_import"] = len(pending_transactions)

        if any(
            summary[record_type]["rejected"] > 0
            for record_type in ("customers", "transactions")
        ):
            connection.rollback()
            summary["status"] = "rejected"
            return _finalize_summary(summary)

        if dry_run:
            connection.rollback()
            summary["status"] = "dry_run_passed"
            return _finalize_summary(summary)

        try:
            connection.executemany(
                """
                INSERT INTO customers (
                    customer_id, full_name, email, phone, category, status,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    tuple(customer[field] for field in CUSTOMER_FIELDS)
                    for customer in pending_customers
                ],
            )
            connection.executemany(
                """
                INSERT INTO transactions (
                    transaction_id, customer_id, transaction_type,
                    amount_minor_units, currency, transaction_date,
                    description, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    tuple(transaction[field] for field in TRANSACTION_FIELDS)
                    for transaction in pending_transactions
                ],
            )
            connection.commit()
        except sqlite3.Error:
            connection.rollback()
            _rollback_summary_for_database_error(
                summary, pending_customers, pending_transactions
            )
            return _finalize_summary(summary)

        summary["customers"]["successfully_imported"] = len(pending_customers)
        summary["transactions"]["successfully_imported"] = len(pending_transactions)
        summary["status"] = "imported"
        return _finalize_summary(summary)
    except (DatasetImportError, OSError, sqlite3.Error) as error:
        if connection is not None:
            connection.rollback()
        summary["status"] = "failed"
        reason = (
            str(error)
            if isinstance(error, DatasetImportError)
            else "Unable to access the target database. Check its schema and file access."
        )
        _reject(summary, "batch", None, None, reason)
        return _finalize_summary(summary)
    finally:
        if connection is not None:
            connection.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        dest="dry_run",
        action="store_true",
        help="Validate and report without writing (the default).",
    )
    mode.add_argument(
        "--apply",
        dest="dry_run",
        action="store_false",
        help="Atomically insert valid records; existing records are never changed.",
    )
    parser.set_defaults(dry_run=True)
    parser.add_argument("--customers", type=Path, default=CUSTOMERS_CSV)
    parser.add_argument("--transactions", type=Path, default=TRANSACTIONS_CSV)
    parser.add_argument(
        "--database",
        type=Path,
        default=DATABASE_PATH,
        help="Target SQLite file. The database must already exist.",
    )
    args = parser.parse_args()

    summary = import_synthetic_dataset(
        args.customers,
        args.transactions,
        args.database,
        dry_run=args.dry_run,
    )
    print(json.dumps(summary, indent=2, sort_keys=True))
    if summary["status"] not in ("dry_run_passed", "imported"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
