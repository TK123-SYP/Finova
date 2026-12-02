"""Transparent high-value customer ranking for exploratory use."""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence


@dataclass(frozen=True)
class HighValueCustomer:
    customer_id: str
    score: int
    tier: str
    completed_transactions: int
    recency_days: int | None
    category: str
    status: str
    factors: tuple[str, ...]


def identify_high_value_customers(
    activity_rows: Sequence[Mapping[str, Any]],
    as_of: datetime | None = None,
) -> tuple[HighValueCustomer, ...]:
    """Rank customers using activity frequency, recency, category, and profile status."""
    reference_date = as_of or datetime.now(timezone.utc)
    if reference_date.tzinfo is None or reference_date.utcoffset() is None:
        raise ValueError("The high-value reference date must include a timezone.")
    reference_date = reference_date.astimezone(timezone.utc)

    customers: list[HighValueCustomer] = []
    for row in activity_rows:
        customer_id = str(row.get("customer_id") or "").strip()
        if not customer_id:
            raise ValueError("High-value activity contains a missing customer ID.")
        category = str(row.get("category") or "")
        status = str(row.get("status") or "")
        if category not in ("Retail", "Premium", "Business"):
            raise ValueError("High-value activity contains an invalid category.")
        if status not in ("Active", "Inactive", "At Risk"):
            raise ValueError("High-value activity contains an invalid status.")

        try:
            completed = int(row.get("completed_transaction_count") or 0)
        except (TypeError, ValueError) as error:
            raise ValueError("High-value activity contains an invalid count.") from error
        if completed < 0:
            raise ValueError("Completed transaction counts cannot be negative.")

        recency_days: int | None = None
        date_text = row.get("last_transaction_date")
        if date_text:
            try:
                last_transaction = datetime.fromisoformat(str(date_text))
            except ValueError as error:
                raise ValueError("High-value activity contains an invalid date.") from error
            if last_transaction.tzinfo is None or last_transaction.utcoffset() is None:
                raise ValueError("High-value transaction dates must include a timezone.")
            recency_days = max(
                0,
                int(
                    (reference_date - last_transaction.astimezone(timezone.utc)).total_seconds()
                    // 86400
                ),
            )

        score = 0
        factors: list[str] = []
        if completed >= 30:
            score += 45
            factors.append("At least 30 completed transactions")
        elif completed >= 15:
            score += 35
            factors.append("15 or more completed transactions")
        elif completed >= 5:
            score += 20
            factors.append("Regular completed transaction activity")
        else:
            factors.append("Limited completed transaction history")

        if recency_days is not None and recency_days <= 30:
            score += 25
            factors.append("Activity within the last 30 days")
        elif recency_days is not None and recency_days <= 90:
            score += 15
            factors.append("Activity within the last 90 days")
        elif recency_days is not None:
            factors.append("No recent transaction activity")
        else:
            factors.append("No transaction history")

        if category in ("Premium", "Business"):
            score += 20
            factors.append(f"{category} customer category")
        if status == "Active":
            score += 10
            factors.append("Active customer profile")
        elif status == "At Risk":
            factors.append("Customer profile marked at risk")

        score = min(100, score)
        if score >= 70:
            tier = "High"
        elif score >= 45:
            tier = "Medium"
        else:
            tier = "Low"
        customers.append(
            HighValueCustomer(
                customer_id=customer_id,
                score=score,
                tier=tier,
                completed_transactions=completed,
                recency_days=recency_days,
                category=category,
                status=status,
                factors=tuple(factors),
            )
        )

    return tuple(sorted(customers, key=lambda item: (-item.score, item.customer_id)))
