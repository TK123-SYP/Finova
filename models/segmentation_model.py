"""K-Means customer segmentation using currency-separated activity features."""

import re
import warnings
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.exceptions import ConvergenceWarning
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import StandardScaler


MAX_CLUSTERS = 8
DEFAULT_RANDOM_STATE = 2026


@dataclass(frozen=True)
class CustomerFeatureSet:
    features: pd.DataFrame
    customer_count: int
    excluded_customer_count: int
    minimum_transactions: int
    reference_date: str
    currency_codes: tuple[str, ...]


@dataclass(frozen=True)
class CustomerSegmentationResult:
    assignments: pd.DataFrame
    cluster_summary: pd.DataFrame
    silhouette_score: float
    feature_count: int


def _initial_customer_state(
    currency_codes: Sequence[str],
    transaction_types: Sequence[str],
) -> dict[str, Any]:
    return {
        "transaction_count": 0,
        "currency_counts": dict.fromkeys(currency_codes, 0),
        "amount_minor_units": dict.fromkeys(currency_codes, 0),
        "transaction_type_counts": dict.fromkeys(transaction_types, 0),
        "last_transaction_date": None,
    }


def _parse_utc_date(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise ValueError("Transaction history contains an invalid date.") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Transaction dates must include a timezone.")
    return parsed.astimezone(timezone.utc)


def _feature_type_key(transaction_type: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", transaction_type.casefold()).strip("_")


def build_customer_features(
    activity_rows: Sequence[Mapping[str, Any]],
    currency_minor_units: Mapping[str, int],
    transaction_types: Sequence[str],
    minimum_transactions: int = 3,
    as_of: datetime | None = None,
) -> CustomerFeatureSet:
    """Create one numeric row per eligible customer; currency amounts stay separate."""
    if minimum_transactions < 1:
        raise ValueError("Minimum transaction history must be at least one.")
    if not currency_minor_units or not transaction_types:
        raise ValueError("Currency and transaction-type definitions are required.")

    currency_codes = tuple(sorted(currency_minor_units))
    allowed_types = tuple(transaction_types)
    customers: dict[str, dict[str, Any]] = {}
    transaction_dates: list[datetime] = []

    for row in activity_rows:
        customer_id = str(row.get("customer_id") or "").strip()
        if not customer_id:
            raise ValueError("Segmentation data contains a missing customer ID.")
        if customer_id not in customers:
            customers[customer_id] = _initial_customer_state(
                currency_codes, allowed_types
            )

        try:
            transaction_count = int(row.get("transaction_count") or 0)
            amount_minor_units = int(row.get("total_amount_minor_units") or 0)
        except (TypeError, ValueError) as error:
            raise ValueError("Segmentation data contains invalid aggregate values.") from error
        if transaction_count < 0 or amount_minor_units < 0:
            raise ValueError("Segmentation aggregates cannot be negative.")
        if transaction_count == 0:
            continue

        currency = row.get("currency")
        transaction_type = row.get("transaction_type")
        date_text = row.get("last_transaction_date")
        if currency not in currency_minor_units:
            raise ValueError("Segmentation data contains an unsupported currency.")
        if transaction_type not in allowed_types:
            raise ValueError("Segmentation data contains an unsupported transaction type.")
        if not isinstance(date_text, str) or not date_text:
            raise ValueError("Transaction history is missing a last transaction date.")

        state = customers[customer_id]
        state["transaction_count"] += transaction_count
        state["currency_counts"][currency] += transaction_count
        state["amount_minor_units"][currency] += amount_minor_units
        state["transaction_type_counts"][transaction_type] += transaction_count
        parsed_date = _parse_utc_date(date_text)
        previous_date = state["last_transaction_date"]
        if previous_date is None or parsed_date > previous_date:
            state["last_transaction_date"] = parsed_date
        transaction_dates.append(parsed_date)

    reference_date = as_of if as_of is not None else datetime.now(timezone.utc)
    if reference_date.tzinfo is None or reference_date.utcoffset() is None:
        raise ValueError("The segmentation reference date must include a timezone.")
    reference_date = reference_date.astimezone(timezone.utc)
    if transaction_dates:
        reference_date = max(reference_date, max(transaction_dates))
    feature_records = []
    feature_columns = ["transaction_count", "recency_days"]
    feature_columns.extend(
        f"transaction_count_{currency}" for currency in currency_codes
    )
    feature_columns.extend(f"amount_total_{currency}" for currency in currency_codes)
    type_keys = {
        transaction_type: _feature_type_key(transaction_type)
        for transaction_type in allowed_types
    }
    feature_columns.extend(
        f"transaction_type_share_{type_keys[transaction_type]}"
        for transaction_type in allowed_types
    )

    for customer_id in sorted(customers):
        state = customers[customer_id]
        total_transactions = state["transaction_count"]
        last_transaction_date = state["last_transaction_date"]
        if total_transactions < minimum_transactions:
            continue
        if last_transaction_date is None:
            raise ValueError("Eligible customer is missing transaction history.")

        record: dict[str, float | int | str] = {
            "customer_id": customer_id,
            "transaction_count": total_transactions,
            "recency_days": max(
                0.0,
                (reference_date - last_transaction_date).total_seconds() / 86400,
            ),
        }
        for currency in currency_codes:
            record[f"transaction_count_{currency}"] = state["currency_counts"][
                currency
            ]
            scale = currency_minor_units[currency]
            record[f"amount_total_{currency}"] = (
                state["amount_minor_units"][currency] / (10**scale)
            )
        for transaction_type in allowed_types:
            record[f"transaction_type_share_{type_keys[transaction_type]}"] = (
                state["transaction_type_counts"][transaction_type]
                / total_transactions
            )
        feature_records.append(record)

    if feature_records:
        features = pd.DataFrame(feature_records).set_index("customer_id")
        features = features.loc[:, feature_columns]
    else:
        features = pd.DataFrame(columns=feature_columns, dtype=float)
        features.index.name = "customer_id"

    return CustomerFeatureSet(
        features=features,
        customer_count=len(customers),
        excluded_customer_count=len(customers) - len(feature_records),
        minimum_transactions=minimum_transactions,
        reference_date=reference_date.isoformat(timespec="seconds"),
        currency_codes=currency_codes,
    )


def fit_customer_segments(
    feature_set: CustomerFeatureSet,
    cluster_count: int,
    random_state: int = DEFAULT_RANDOM_STATE,
) -> CustomerSegmentationResult:
    """Scale customer behavior features and fit a deterministic K-Means model."""
    if cluster_count < 2 or cluster_count > MAX_CLUSTERS:
        raise ValueError(f"Choose between 2 and {MAX_CLUSTERS} clusters.")
    eligible_count = len(feature_set.features)
    if eligible_count < 3:
        raise ValueError("At least three eligible customers are needed for segmentation.")
    if cluster_count >= eligible_count:
        raise ValueError(
            "Cluster count must be lower than the number of eligible customers."
        )

    raw_features = feature_set.features.astype(float)
    if raw_features.isna().any().any() or not np.isfinite(raw_features.to_numpy()).all():
        raise ValueError("Segmentation features contain missing or invalid values.")
    variable_columns = raw_features.columns[raw_features.nunique() > 1]
    if len(variable_columns) == 0:
        raise ValueError("Customer activity is identical; meaningful clusters are unavailable.")

    scaled_features = StandardScaler().fit_transform(
        raw_features.loc[:, variable_columns]
    )
    model = KMeans(
        n_clusters=cluster_count,
        random_state=random_state,
        n_init=20,
    )
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", ConvergenceWarning)
            labels = model.fit_predict(scaled_features)
    except ConvergenceWarning as error:
        raise ValueError(
            "There are fewer distinct customer profiles than the requested clusters."
        ) from error

    distinct_labels = np.unique(labels)
    if len(distinct_labels) != cluster_count:
        raise ValueError(
            "There are fewer distinct customer profiles than the requested clusters."
        )

    score = float(silhouette_score(scaled_features, labels))
    assignments = pd.DataFrame(
        {
            "customer_id": feature_set.features.index.astype(str),
            "cluster": labels + 1,
            "transaction_count": feature_set.features["transaction_count"].to_numpy(),
            "recency_days": feature_set.features["recency_days"].round(1).to_numpy(),
        }
    )

    summary_rows = []
    for cluster_label in sorted(int(label + 1) for label in distinct_labels):
        member_ids = assignments.loc[
            assignments["cluster"] == cluster_label, "customer_id"
        ]
        member_features = raw_features.loc[member_ids]
        summary: dict[str, int | float] = {
            "cluster": cluster_label,
            "customers": len(member_ids),
            "average_transactions": round(
                float(member_features["transaction_count"].mean()), 1
            ),
            "average_recency_days": round(
                float(member_features["recency_days"].mean()), 1
            ),
        }
        for currency in feature_set.currency_codes:
            summary[f"average_amount_{currency}"] = float(
                member_features[f"amount_total_{currency}"].mean()
            )
        summary_rows.append(summary)

    return CustomerSegmentationResult(
        assignments=assignments,
        cluster_summary=pd.DataFrame(summary_rows),
        silhouette_score=score,
        feature_count=len(variable_columns),
    )