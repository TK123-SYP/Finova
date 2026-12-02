"""Transparent rule-based churn-risk scoring for the Finova prototype."""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence


LOW_RISK_LIMIT = 40
MEDIUM_RISK_LIMIT = 70


@dataclass(frozen=True)
class ChurnRisk:
    customer_id: str
    risk_score: int
    risk_level: str
    completed_count: int
    recency_days: int | None
    recent_activity_count: int
    earlier_activity_count: int
    factors: tuple[str, ...]


@dataclass(frozen=True)
class ChurnAssessment:
    as_of: str
    risks: tuple[ChurnRisk, ...]


def _parse_utc_date(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise ValueError("Churn activity contains an invalid transaction date.") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Churn transaction dates must include a timezone.")
    return parsed.astimezone(timezone.utc)


def assess_customer_churn(
    activity_rows: Sequence[Mapping[str, Any]],
    as_of: datetime | None = None,
) -> ChurnAssessment:
    """Score exploratory churn risk from recency, frequency, and activity decline."""
    reference_date = as_of or datetime.now(timezone.utc)
    if reference_date.tzinfo is None or reference_date.utcoffset() is None:
        raise ValueError("The churn reference date must include a timezone.")
    reference_date = reference_date.astimezone(timezone.utc)

    risks: list[ChurnRisk] = []
    for row in activity_rows:
        customer_id = str(row.get("customer_id") or "").strip()
        if not customer_id:
            raise ValueError("Churn activity contains a missing customer ID.")

        try:
            transaction_count = int(row.get("transaction_count") or 0)
            completed_count = int(row.get("completed_count") or 0)
            failed_count = int(row.get("failed_count") or 0)
            reversed_count = int(row.get("reversed_count") or 0)
            pending_count = int(row.get("pending_count") or 0)
            recent_count = int(row.get("recent_activity_count") or 0)
            earlier_count = int(row.get("earlier_activity_count") or 0)
        except (TypeError, ValueError) as error:
            raise ValueError("Churn activity contains invalid aggregate values.") from error
        if min(
            transaction_count,
            completed_count,
            failed_count,
            reversed_count,
            pending_count,
            recent_count,
            earlier_count,
        ) < 0:
            raise ValueError("Churn activity counts cannot be negative.")

        date_text = row.get("last_transaction_date")
        recency_days: int | None = None
        if date_text:
            if not isinstance(date_text, str):
                raise ValueError("Churn activity contains an invalid transaction date.")
            last_date = _parse_utc_date(date_text)
            recency_days = max(0, int((reference_date - last_date).total_seconds() // 86400))

        score = 0
        factors: list[str] = []

        if recency_days is None:
            score += 70
            factors.append("No recorded transaction activity")
        elif recency_days <= 30:
            factors.append("Recent transaction activity")
        elif recency_days <= 60:
            score += 10
            factors.append("No activity in the last 30 days")
        elif recency_days <= 90:
            score += 25
            factors.append("No activity for 31-90 days")
        elif recency_days <= 180:
            score += 45
            factors.append("No activity for 91-180 days")
        else:
            score += 70
            factors.append("No activity for more than 180 days")

        if completed_count == 0:
            score += 20
            factors.append("No completed transactions")
        elif completed_count < 3:
            score += 15
            factors.append("Limited completed transaction history")

        if transaction_count > 0 and recent_count == 0 and earlier_count > 0:
            score += 20
            factors.append("No activity in the recent 90-day period")
        elif earlier_count > 0 and recent_count * 2 < earlier_count:
            score += 15
            factors.append("Recent activity is less than half of earlier activity")

        failure_share = (failed_count + reversed_count) / transaction_count if transaction_count else 0
        if failure_share >= 0.25:
            score += 15
            factors.append("High failed or reversed transaction share")
        elif failure_share >= 0.10:
            score += 7
            factors.append("Some failed or reversed transactions")

        risk_score = min(100, score)
        if risk_score < LOW_RISK_LIMIT:
            risk_level = "Low"
        elif risk_score < MEDIUM_RISK_LIMIT:
            risk_level = "Medium"
        else:
            risk_level = "High"

        risks.append(
            ChurnRisk(
                customer_id=customer_id,
                risk_score=risk_score,
                risk_level=risk_level,
                completed_count=completed_count,
                recency_days=recency_days,
                recent_activity_count=recent_count,
                earlier_activity_count=earlier_count,
                factors=tuple(factors),
            )
        )

    risks.sort(key=lambda item: (-item.risk_score, item.customer_id))
    return ChurnAssessment(
        as_of=reference_date.isoformat(timespec="seconds"),
        risks=tuple(risks),
    )