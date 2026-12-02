"""Explainable, activity-based banking service suggestions."""

from dataclasses import dataclass
from typing import Any, Mapping, Sequence


MINIMUM_ELIGIBLE_TRANSACTIONS = 3
MAXIMUM_MINIMUM_TRANSACTIONS = 25
MAX_RECOMMENDATIONS = 6

_SUPPORTED_TRANSACTION_TYPES = {
    "Card Payment",
    "Transfer",
    "Deposit",
    "Withdrawal",
    "Direct Debit",
    "Fee",
    "Refund",
}


@dataclass(frozen=True)
class ProductSuggestion:
    product_name: str
    rationale: str
    activity_count: int


@dataclass(frozen=True)
class RecommendationResult:
    completed_transaction_count: int
    minimum_transactions: int
    suggestions: tuple[ProductSuggestion, ...]

    @property
    def eligible(self) -> bool:
        return self.completed_transaction_count >= self.minimum_transactions


def generate_product_recommendations(
    activity_rows: Sequence[Mapping[str, Any]],
    minimum_transactions: int = MINIMUM_ELIGIBLE_TRANSACTIONS,
    maximum_recommendations: int = 3,
) -> RecommendationResult:
    """Suggest optional banking services from completed transaction-type counts."""
    if not isinstance(minimum_transactions, int) or isinstance(
        minimum_transactions, bool
    ):
        raise ValueError("Minimum transaction history must be a whole number.")
    if not 1 <= minimum_transactions <= MAXIMUM_MINIMUM_TRANSACTIONS:
        raise ValueError(
            f"Minimum transaction history must be between 1 and "
            f"{MAXIMUM_MINIMUM_TRANSACTIONS}."
        )
    if not isinstance(maximum_recommendations, int) or isinstance(
        maximum_recommendations, bool
    ):
        raise ValueError("Recommendation count must be a whole number.")
    if not 1 <= maximum_recommendations <= MAX_RECOMMENDATIONS:
        raise ValueError(
            f"Choose between 1 and {MAX_RECOMMENDATIONS} recommendations."
        )

    type_counts = dict.fromkeys(_SUPPORTED_TRANSACTION_TYPES, 0)
    for row in activity_rows:
        transaction_type = row.get("transaction_type")
        try:
            transaction_count = int(row.get("transaction_count") or 0)
        except (TypeError, ValueError) as error:
            raise ValueError("Transaction activity contains an invalid count.") from error
        if transaction_count < 0:
            raise ValueError("Transaction counts cannot be negative.")
        if transaction_count == 0:
            continue
        if transaction_type not in _SUPPORTED_TRANSACTION_TYPES:
            raise ValueError("Transaction activity contains an unsupported type.")
        type_counts[transaction_type] += transaction_count

    completed_total = sum(type_counts.values())
    suggestions: list[ProductSuggestion] = []
    if completed_total >= minimum_transactions:
        card_payments = type_counts["Card Payment"]
        transfers = type_counts["Transfer"]
        deposits = type_counts["Deposit"]
        direct_debits = type_counts["Direct Debit"]
        spending_activity = (
            card_payments + direct_debits + type_counts["Withdrawal"]
        )

        if card_payments >= 3:
            suggestions.append(
                ProductSuggestion(
                    "Card controls and digital wallet",
                    "Repeated card activity may make card controls and wallet tools "
                    "useful to explore.",
                    card_payments,
                )
            )
        if transfers >= 3:
            suggestions.append(
                ProductSuggestion(
                    "Transfer and payee management",
                    "Repeated transfer activity may benefit from saved payees and "
                    "transfer-management tools.",
                    transfers,
                )
            )
        if direct_debits >= 2:
            suggestions.append(
                ProductSuggestion(
                    "Payment calendar and reminders",
                    "Multiple direct debits suggest a payment calendar or reminder "
                    "service could be useful.",
                    direct_debits,
                )
            )
        if deposits >= 3:
            suggestions.append(
                ProductSuggestion(
                    "Savings goal tracker",
                    "Repeated deposits provide a basis to explore optional savings "
                    "goal-tracking tools; they do not indicate affordability.",
                    deposits,
                )
            )
        if spending_activity >= 5:
            suggestions.append(
                ProductSuggestion(
                    "Spending insights",
                    "Card, direct-debit, and withdrawal activity may make spending "
                    "summaries useful.",
                    spending_activity,
                )
            )
        if completed_total >= 10:
            suggestions.append(
                ProductSuggestion(
                    "Transaction alerts",
                    "Regular completed activity may make configurable transaction "
                    "alerts useful.",
                    completed_total,
                )
            )

    suggestions.sort(key=lambda item: (-item.activity_count, item.product_name))
    return RecommendationResult(
        completed_transaction_count=completed_total,
        minimum_transactions=minimum_transactions,
        suggestions=tuple(suggestions[:maximum_recommendations]),
    )