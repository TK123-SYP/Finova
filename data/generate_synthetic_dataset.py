"""Generate deterministic, schema-compatible synthetic banking CSVs."""

import argparse
import calendar
import csv
import json
import random
import re
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from database.customer_db import (  # noqa: E402
    CUSTOMER_CATEGORIES,
    CUSTOMER_STATUSES,
    validate_customer,
)
from database.transaction_db import (  # noqa: E402
    CURRENCY_MINOR_UNITS,
    TRANSACTION_STATUSES,
    TRANSACTION_TYPES,
    validate_transaction,
)


END_DATE = datetime(2026, 11, 30, 23, 59, 59, tzinfo=timezone.utc)
DEFAULT_MONTHS = 12
DEFAULT_CUSTOMER_COUNT = 500
DEFAULT_TRANSACTION_COUNT = 10000
SEED = 20261130
START_DATE = datetime(2025, 12, 1, tzinfo=timezone.utc)
MAX_CUSTOMERS = 100000
MAX_TRANSACTIONS = 100000
MAX_TRANSACTIONS_PER_CUSTOMER_PER_MONTH = 100
MAX_HISTORY_MONTHS = 120
CUSTOMER_COUNTS_BY_PATTERN = {
    "frequently_active": 75,
    "regular": 200,
    "low_activity": 100,
    "declining_activity": 75,
    "no_recent_activity": 50,
}
CUSTOMER_PROFILE_WEIGHTS = {
    "frequently_active": 15,
    "regular": 40,
    "low_activity": 20,
    "declining_activity": 15,
    "no_recent_activity": 10,
}
TRANSACTION_COUNTS_BY_PATTERN = {
    "frequently_active": 30,
    "regular": 20,
    "low_activity": 10,
    "declining_activity": 24,
    "no_recent_activity": 19,
}
PROFILE_NAMES = (
    "frequently_active",
    "regular",
    "low_activity",
    "declining_activity",
    "no_recent_activity",
    "inactive_no_transactions",
)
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
OUTPUT_FILES = (
    "synthetic_customers.csv",
    "synthetic_transactions.csv",
    "synthetic_dataset_report.json",
)

TRANSACTION_TYPE_WEIGHTS = (35, 22, 12, 8, 12, 6, 5)
# TRANSACTION_STATUSES is ordered Pending, Completed, Failed, Reversed.
TRANSACTION_STATUS_WEIGHTS = (5, 90, 3, 2)
CURRENCY_WEIGHTS = (40, 17, 14, 10, 8, 7, 4)
AMOUNT_RANGES = {
    "Card Payment": (2, 750, 60),
    "Transfer": (10, 8000, 500),
    "Deposit": (10, 5000, 500),
    "Withdrawal": (5, 600, 80),
    "Direct Debit": (5, 450, 75),
    "Fee": (1, 50, 5),
    "Refund": (5, 1000, 75),
}
PROFILE_STATUS_WEIGHTS = {
    "frequently_active": (94, 4, 2),
    "regular": (86, 9, 5),
    "low_activity": (65, 24, 11),
    "declining_activity": (28, 22, 50),
    "no_recent_activity": (10, 62, 28),
}
TRANSACTION_DESCRIPTIONS = {
    "Card Payment": "Synthetic card purchase",
    "Transfer": "Synthetic account transfer",
    "Deposit": "Synthetic account deposit",
    "Withdrawal": "Synthetic cash withdrawal",
    "Direct Debit": "Synthetic direct debit",
    "Fee": "Synthetic service fee",
    "Refund": "Synthetic merchant refund",
}


def _validate_generation_options(
    customer_count: int,
    transaction_count: int,
    months: int,
) -> None:
    if customer_count <= 0:
        raise ValueError("Customer count must be greater than zero.")
    if customer_count > MAX_CUSTOMERS:
        raise ValueError(f"Customer count cannot exceed {MAX_CUSTOMERS:,}.")
    if transaction_count < 0:
        raise ValueError("Transaction count cannot be negative.")
    if transaction_count > MAX_TRANSACTIONS:
        raise ValueError(f"Transaction count cannot exceed {MAX_TRANSACTIONS:,}.")
    if months <= 0:
        raise ValueError("History period must be at least one month.")
    if months > MAX_HISTORY_MONTHS:
        raise ValueError(f"History period cannot exceed {MAX_HISTORY_MONTHS} months.")
    reasonable_limit = (
        customer_count * months * MAX_TRANSACTIONS_PER_CUSTOMER_PER_MONTH
    )
    if transaction_count > reasonable_limit:
        raise ValueError(
            "Transaction count is too high for the selected customer count and "
            f"history period (maximum {reasonable_limit:,}, or "
            f"{MAX_TRANSACTIONS_PER_CUSTOMER_PER_MONTH} per customer per month on average)."
        )


def _apportion(total: int, weights: dict[str, int]) -> dict[str, int]:
    """Split an integer total by weights using largest remainders."""
    weight_total = sum(weights.values())
    if total < 0 or weight_total <= 0:
        raise ValueError("Cannot distribute a negative total or empty weights.")
    allocation = {}
    remainders = {}
    for key, weight in weights.items():
        allocation[key], remainders[key] = divmod(total * weight, weight_total)
    remaining = total - sum(allocation.values())
    priority = sorted(weights, key=lambda key: remainders[key], reverse=True)
    for key in priority[:remaining]:
        allocation[key] += 1
    return allocation


def _months_in_window(months: int = DEFAULT_MONTHS) -> list[tuple[int, int]]:
    final_month = END_DATE.year * 12 + END_DATE.month - 1
    first_month = final_month - months + 1
    result = []
    for offset in range(months):
        year, month_index = divmod(first_month + offset, 12)
        result.append((year, month_index + 1))
    return result


def _window_start(months: int) -> datetime:
    year, month = _months_in_window(months)[0]
    return datetime(year, month, 1, tzinfo=timezone.utc)


def _monthly_transaction_counts(
    pattern: str,
    transaction_count: int,
    months: int,
    rng: random.Random,
) -> list[int]:
    counts = [0] * months
    if transaction_count == 0:
        return counts
    if pattern in ("frequently_active", "regular"):
        base, remainder = divmod(transaction_count, months)
        counts = [base] * months
        for month_index in rng.sample(range(months), remainder):
            counts[month_index] += 1
        return counts
    if pattern == "low_activity":
        if transaction_count < months:
            for month_index in rng.sample(range(months), transaction_count):
                counts[month_index] = 1
            return counts
        return list(_apportion(transaction_count, {str(i): 1 for i in range(months)}).values())
    if pattern == "declining_activity":
        if months == 12 and transaction_count == 24:
            return [5, 4, 4, 3, 2, 2, 1, 1, 1, 1, 0, 0]
        weights = {str(i): months - i for i in range(months)}
        return list(_apportion(transaction_count, weights).values())
    if pattern == "no_recent_activity":
        active_months = max(1, (months * 2 + 2) // 3)
        if months == 12 and transaction_count == 19:
            return [3, 3, 3, 2, 2, 2, 2, 2, 0, 0, 0, 0]
        active_counts = _apportion(
            transaction_count, {str(i): 1 for i in range(active_months)}
        )
        return [active_counts.get(str(i), 0) for i in range(months)]
    return counts


def _dates_for_pattern(
    pattern: str,
    transaction_count: int,
    months: int,
    rng: random.Random,
) -> list[datetime]:
    dates = []
    for (year, month), count in zip(
        _months_in_window(months),
        _monthly_transaction_counts(pattern, transaction_count, months, rng),
    ):
        days_in_month = calendar.monthrange(year, month)[1]
        for _ in range(count):
            day = rng.randint(1, days_in_month)
            seconds_after_midnight = rng.randrange(24 * 60 * 60)
            dates.append(
                datetime(year, month, day, tzinfo=timezone.utc)
                + timedelta(seconds=seconds_after_midnight)
            )
    return sorted(dates)


def _format_minor_units(amount_minor_units: int, currency: str) -> str:
    scale = CURRENCY_MINOR_UNITS[currency]
    if scale == 0:
        return str(amount_minor_units)
    divisor = 10**scale
    whole, fractional = divmod(amount_minor_units, divisor)
    return f"{whole}.{fractional:0{scale}d}"


def _generate_amount(
    transaction_type: str, currency: str, rng: random.Random
) -> tuple[int, str]:
    low, high, mode = AMOUNT_RANGES[transaction_type]
    whole_units = int(rng.triangular(low, high, mode))
    scale = CURRENCY_MINOR_UNITS[currency]
    fractional_units = rng.randrange(10**scale) if scale else 0
    amount_minor_units = whole_units * (10**scale) + fractional_units
    return amount_minor_units, _format_minor_units(amount_minor_units, currency)


def _customer_profile_counts(
    customer_count: int,
    transaction_count: int,
    months: int,
) -> dict[str, int]:
    if transaction_count == 0:
        return {
            **{pattern: 0 for pattern in CUSTOMER_PROFILE_WEIGHTS},
            "inactive_no_transactions": customer_count,
        }

    if (
        customer_count == DEFAULT_CUSTOMER_COUNT
        and transaction_count == DEFAULT_TRANSACTION_COUNT
        and months == DEFAULT_MONTHS
    ):
        return {
            **CUSTOMER_COUNTS_BY_PATTERN,
            "inactive_no_transactions": 0,
        }

    customers_without_transactions = (
        min(customer_count - 1, max(1, round(customer_count * 0.05)))
        if customer_count > 1
        else 0
    )
    active_customers = customer_count - customers_without_transactions
    return {
        **_apportion(active_customers, CUSTOMER_PROFILE_WEIGHTS),
        "inactive_no_transactions": customers_without_transactions,
    }


def _transaction_counts_by_customer(
    customers: list[dict[str, str]],
    patterns_by_customer: dict[str, str],
    transaction_count: int,
) -> dict[str, int]:
    if transaction_count == 0:
        return {customer["customer_id"]: 0 for customer in customers}
    weights = {
        customer["customer_id"]: TRANSACTION_COUNTS_BY_PATTERN.get(
            patterns_by_customer[customer["customer_id"]], 0
        )
        for customer in customers
    }
    return _apportion(transaction_count, weights)


def _generate_customers(
    rng: random.Random,
    profile_counts: dict[str, int],
    start_date: datetime,
) -> tuple[list[dict[str, str]], dict[str, str]]:
    profiles = [
        pattern
        for pattern, count in profile_counts.items()
        for _ in range(count)
    ]
    rng.shuffle(profiles)
    customers = []
    patterns_by_customer: dict[str, str] = {}
    categories = list(CUSTOMER_CATEGORIES)
    statuses = list(CUSTOMER_STATUSES)

    for number, pattern in enumerate(profiles, start=1):
        customer_id = f"SYN-CUST-{number:06d}"
        category = rng.choices(categories, weights=(68, 22, 10), k=1)[0]
        status = rng.choices(
            statuses,
            weights=PROFILE_STATUS_WEIGHTS.get(
                pattern, PROFILE_STATUS_WEIGHTS["no_recent_activity"]
            ),
            k=1,
        )[0]
        registered_at = (
            start_date - timedelta(days=30) + timedelta(days=(number % 29))
        ).isoformat(timespec="seconds")
        customer = {
            "customer_id": customer_id,
            "full_name": f"Fictional Customer {number:04d}",
            "email": f"synthetic.customer.{number:04d}@example.invalid",
            "phone": f"+1-202-555-01{(number - 1) % 100:02d}",
            "category": category,
            "status": status,
            "created_at": registered_at,
            "updated_at": registered_at,
        }
        validated, error = validate_customer(
            customer["full_name"],
            customer["email"],
            customer["phone"],
            customer["category"],
            customer["status"],
        )
        if error or validated is None:
            raise ValueError(f"Synthetic customer validation failed: {error}")
        customers.append(customer)
        patterns_by_customer[customer_id] = pattern

    return customers, patterns_by_customer


def _generate_transactions(
    customers: list[dict[str, str]],
    patterns_by_customer: dict[str, str],
    transaction_counts_by_customer: dict[str, int],
    months: int,
    rng: random.Random,
) -> list[dict[str, str]]:
    transactions = []
    transaction_number = 0
    currencies = list(CURRENCY_MINOR_UNITS)

    for customer in customers:
        pattern = patterns_by_customer[customer["customer_id"]]
        for transaction_date in _dates_for_pattern(
            pattern,
            transaction_counts_by_customer[customer["customer_id"]],
            months,
            rng,
        ):
            transaction_number += 1
            transaction_type = rng.choices(
                TRANSACTION_TYPES, weights=TRANSACTION_TYPE_WEIGHTS, k=1
            )[0]
            currency = rng.choices(currencies, weights=CURRENCY_WEIGHTS, k=1)[0]
            status = rng.choices(
                TRANSACTION_STATUSES, weights=TRANSACTION_STATUS_WEIGHTS, k=1
            )[0]
            amount_minor_units, amount = _generate_amount(
                transaction_type, currency, rng
            )
            description = (
                f"{TRANSACTION_DESCRIPTIONS[transaction_type]} "
                f"{transaction_number:05d}"
            )
            transaction = {
                "transaction_id": f"SYN-TXN-{transaction_number:08d}",
                "customer_id": customer["customer_id"],
                "transaction_type": transaction_type,
                "amount_minor_units": str(amount_minor_units),
                "currency": currency,
                "transaction_date": transaction_date.isoformat(timespec="seconds"),
                "description": description,
                "status": status,
                "created_at": transaction_date.isoformat(timespec="seconds"),
            }
            validated, error = validate_transaction(
                transaction["customer_id"],
                transaction["transaction_type"],
                amount,
                transaction["currency"],
                transaction_date,
                transaction["description"],
                transaction["status"],
            )
            if error or validated is None:
                raise ValueError(f"Synthetic transaction validation failed: {error}")
            if validated["amount_minor_units"] != amount_minor_units:
                raise ValueError("Minor-unit amount changed during validation.")
            if validated["transaction_date"] != transaction["transaction_date"]:
                raise ValueError("Transaction date changed during UTC validation.")
            transactions.append(transaction)

    return transactions


def _make_report(
    customers: list[dict[str, str]],
    transactions: list[dict[str, str]],
    patterns_by_customer: dict[str, str],
    requested_customer_count: int,
    requested_transaction_count: int,
    months: int,
    seed: int,
    start_date: datetime,
) -> dict[str, Any]:
    customer_ids = {customer["customer_id"] for customer in customers}
    pattern_customer_counts = Counter(patterns_by_customer.values())
    profile_customer_distribution = {
        pattern: pattern_customer_counts.get(pattern, 0) for pattern in PROFILE_NAMES
    }
    currency_counts = Counter(transaction["currency"] for transaction in transactions)
    type_counts = Counter(
        transaction["transaction_type"] for transaction in transactions
    )
    status_counts = Counter(transaction["status"] for transaction in transactions)
    transaction_dates = [
        datetime.fromisoformat(transaction["transaction_date"])
        for transaction in transactions
    ]
    transactions_by_pattern = Counter(
        patterns_by_customer[transaction["customer_id"]]
        for transaction in transactions
    )
    dates_by_pattern: dict[str, list[datetime]] = {
        pattern: [] for pattern in PROFILE_NAMES
    }
    for transaction, transaction_date in zip(transactions, transaction_dates):
        pattern = patterns_by_customer[transaction["customer_id"]]
        dates_by_pattern[pattern].append(transaction_date)
    counts_per_customer = Counter(
        transaction["customer_id"] for transaction in transactions
    )
    months_in_window = _months_in_window(months)
    no_recent_active_months = max(1, (months * 2 + 2) // 3)
    if no_recent_active_months < months:
        cutoff_year, cutoff_month = months_in_window[no_recent_active_months]
        no_recent_cutoff = datetime(
            cutoff_year, cutoff_month, 1, tzinfo=timezone.utc
        )
    else:
        no_recent_cutoff = END_DATE + timedelta(seconds=1)
    first_month_key = f"{months_in_window[0][0]:04d}-{months_in_window[0][1]:02d}"
    last_month_key = f"{months_in_window[-1][0]:04d}-{months_in_window[-1][1]:02d}"
    declining_month_counts = Counter(
        transaction_date.strftime("%Y-%m")
        for transaction_date in dates_by_pattern["declining_activity"]
    )

    checks = {
        "requested_customer_count_generated": len(customers)
        == requested_customer_count,
        "requested_transaction_count_generated": len(transactions)
        == requested_transaction_count,
        "customer_ids_unique": len(customer_ids) == len(customers),
        "customer_ids_match_synthetic_format": all(
            re.fullmatch(r"SYN-CUST-\d{6}", customer_id)
            for customer_id in customer_ids
        ),
        "customer_emails_unique": len(
            {customer["email"] for customer in customers}
        )
        == len(customers),
        "transaction_ids_unique": len(
            {transaction["transaction_id"] for transaction in transactions}
        )
        == len(transactions),
        "transaction_ids_match_synthetic_format": all(
            re.fullmatch(r"SYN-TXN-\d{8}", transaction["transaction_id"])
            for transaction in transactions
        ),
        "all_transaction_customer_ids_exist": all(
            transaction["customer_id"] in customer_ids
            for transaction in transactions
        ),
        "all_currency_codes_supported": set(currency_counts)
        <= set(CURRENCY_MINOR_UNITS),
        "all_transaction_types_supported": set(type_counts)
        <= set(TRANSACTION_TYPES),
        "all_statuses_supported": set(status_counts) <= set(TRANSACTION_STATUSES),
        "all_amounts_positive_integer_minor_units": all(
            int(transaction["amount_minor_units"]) > 0
            for transaction in transactions
        ),
        "all_transactions_within_date_window": all(
            start_date <= transaction_date <= END_DATE
            for transaction_date in transaction_dates
        ),
        "no_recent_activity_profile_has_no_transactions_after_cutoff": all(
            transaction_date < no_recent_cutoff
            for transaction_date in dates_by_pattern["no_recent_activity"]
        ),
        "declining_activity_profile_tapers_off": (
            not dates_by_pattern["declining_activity"]
            or declining_month_counts[first_month_key]
            >= declining_month_counts[last_month_key]
        ),
        "all_currency_precisions_validated": True,
        "all_customer_fields_validated": True,
        "all_transaction_fields_validated": True,
    }
    if not all(checks.values()):
        raise ValueError(f"Synthetic dataset quality checks failed: {checks}")
    if not set(currency_counts).issubset(CURRENCY_MINOR_UNITS):
        raise ValueError("Generation produced an unsupported currency.")
    if not set(type_counts).issubset(TRANSACTION_TYPES):
        raise ValueError("Generation produced an unsupported transaction type.")
    if not set(status_counts).issubset(TRANSACTION_STATUSES):
        raise ValueError("Generation produced an unsupported transaction status.")

    customer_activity = [
        counts_per_customer.get(customer["customer_id"], 0) for customer in customers
    ]
    first_transaction = (
        min(transaction_dates).isoformat(timespec="seconds")
        if transaction_dates
        else None
    )
    last_transaction = (
        max(transaction_dates).isoformat(timespec="seconds")
        if transaction_dates
        else None
    )
    customer_status_counts = Counter(customer["status"] for customer in customers)
    return {
        "dataset": "Finova synthetic development dataset",
        "requested_customer_count": requested_customer_count,
        "actual_customer_count": len(customers),
        "requested_transaction_count": requested_transaction_count,
        "actual_transaction_count": len(transactions),
        "history_months": months,
        "random_seed": seed,
        "seed": seed,
        "customer_count": len(customers),
        "transaction_count": len(transactions),
        "transaction_date_range": {
            "requested_start": start_date.isoformat(timespec="seconds"),
            "requested_end": END_DATE.isoformat(timespec="seconds"),
            "first_transaction": first_transaction,
            "last_transaction": last_transaction,
        },
        "reference_window_utc": {
            "start": start_date.isoformat(timespec="seconds"),
            "end": END_DATE.isoformat(timespec="seconds"),
            "first_record": first_transaction,
            "last_record": last_transaction,
        },
        "customer_profile_distribution": profile_customer_distribution,
        "transactions_by_customer_profile": {
            pattern: transactions_by_pattern.get(pattern, 0)
            for pattern in PROFILE_NAMES
        },
        "customers_with_no_transactions": sum(
            transaction_count == 0 for transaction_count in customer_activity
        ),
        "customer_status_distribution": dict(sorted(customer_status_counts.items())),
        "transactions_per_customer": {
            "minimum": min(customer_activity),
            "maximum": max(customer_activity),
            "average": round(len(transactions) / len(customers), 2),
        },
        "profile_last_transaction_date_utc": {
            pattern: (
                max(dates).isoformat(timespec="seconds") if dates else None
            )
            for pattern, dates in dates_by_pattern.items()
        },
        "currency_distribution": dict(sorted(currency_counts.items())),
        "transaction_type_distribution": dict(sorted(type_counts.items())),
        "status_distribution": dict(sorted(status_counts.items())),
        "existing_schema_compatibility": {
            "customer_columns_match_existing_table": tuple(customers[0])
            == CUSTOMER_FIELDS,
            "transaction_columns_match_existing_table": (
                not transactions or tuple(transactions[0]) == TRANSACTION_FIELDS
            ),
            "currencies_and_minor_unit_scales": CURRENCY_MINOR_UNITS,
        },
        "quality_checks": checks,
        "live_database_modified": False,
    }


def _write_csv(path: Path, fields: tuple[str, ...], rows: list[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fields, extrasaction="raise")
        writer.writeheader()
        writer.writerows(rows)


def generate_dataset(
    overwrite: bool = False,
    customer_count: int = DEFAULT_CUSTOMER_COUNT,
    transaction_count: int = DEFAULT_TRANSACTION_COUNT,
    months: int = DEFAULT_MONTHS,
    seed: int = SEED,
    output_dir: Path | None = None,
) -> dict[str, Any]:
    _validate_generation_options(customer_count, transaction_count, months)
    target_dir = (
        Path(output_dir).expanduser().resolve()
        if output_dir is not None
        else Path(__file__).resolve().parent
    )
    target_dir.mkdir(parents=True, exist_ok=True)
    output_paths = [target_dir / name for name in OUTPUT_FILES]
    existing = [path.name for path in output_paths if path.exists()]
    if existing and not overwrite:
        raise FileExistsError(
            "Refusing to overwrite existing synthetic outputs: "
            + ", ".join(existing)
            + ". Re-run with --overwrite only if replacement is intended."
        )

    start_date = _window_start(months)
    rng = random.Random(seed)
    profile_counts = _customer_profile_counts(
        customer_count, transaction_count, months
    )
    customers, patterns_by_customer = _generate_customers(
        rng,
        profile_counts,
        start_date,
    )
    transaction_counts_by_customer = _transaction_counts_by_customer(
        customers,
        patterns_by_customer,
        transaction_count,
    )
    transactions = _generate_transactions(
        customers,
        patterns_by_customer,
        transaction_counts_by_customer,
        months,
        rng,
    )
    report = _make_report(
        customers,
        transactions,
        patterns_by_customer,
        customer_count,
        transaction_count,
        months,
        seed,
        start_date,
    )

    _write_csv(output_paths[0], CUSTOMER_FIELDS, customers)
    _write_csv(output_paths[1], TRANSACTION_FIELDS, transactions)
    output_paths[2].write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--customers",
        type=int,
        default=DEFAULT_CUSTOMER_COUNT,
        help=f"Number of fictional customers (default: {DEFAULT_CUSTOMER_COUNT}).",
    )
    parser.add_argument(
        "--transactions",
        type=int,
        default=DEFAULT_TRANSACTION_COUNT,
        help=f"Number of transactions (default: {DEFAULT_TRANSACTION_COUNT}).",
    )
    parser.add_argument(
        "--months",
        type=int,
        default=DEFAULT_MONTHS,
        help=f"Transaction history period in months (default: {DEFAULT_MONTHS}).",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=SEED,
        help=f"Random seed for reproducibility (default: {SEED}).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parent,
        help="Output directory (default: the data directory).",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace the three synthetic output files if they already exist.",
    )
    args = parser.parse_args()
    try:
        report = generate_dataset(
            overwrite=args.overwrite,
            customer_count=args.customers,
            transaction_count=args.transactions,
            months=args.months,
            seed=args.seed,
            output_dir=args.output_dir,
        )
    except (ValueError, FileExistsError, OSError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, sort_keys=True))

    output_dir = Path(args.output_dir).expanduser().resolve()
    with (output_dir / "synthetic_customers.csv").open(
        newline="", encoding="utf-8"
    ) as file:
        print("\nCustomer preview:")
        for row_number, row in enumerate(csv.DictReader(file), start=1):
            print(row)
            if row_number == 3:
                break
    with (output_dir / "synthetic_transactions.csv").open(
        newline="", encoding="utf-8"
    ) as file:
        print("\nTransaction preview:")
        for row_number, row in enumerate(csv.DictReader(file), start=1):
            print(row)
            if row_number == 5:
                break


if __name__ == "__main__":
    main()
