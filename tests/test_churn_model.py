import unittest
from datetime import datetime, timedelta, timezone

from models.churn_model import LOW_RISK_LIMIT, MEDIUM_RISK_LIMIT, assess_customer_churn


REFERENCE_DATE = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _activity(
    customer_id: str,
    completed: int,
    last_transaction: datetime | None,
    recent: int = 10,
    earlier: int = 10,
    failed: int = 0,
    reversed: int = 0,
    pending: int = 0,
) -> dict[str, object]:
    transaction_count = completed + failed + reversed + pending
    return {
        "customer_id": customer_id,
        "transaction_count": transaction_count,
        "completed_count": completed,
        "failed_count": failed,
        "reversed_count": reversed,
        "pending_count": pending,
        "last_transaction_date": (
            last_transaction.isoformat() if last_transaction is not None else None
        ),
        "recent_activity_count": recent,
        "earlier_activity_count": earlier,
    }


class ChurnModelTests(unittest.TestCase):
    def test_recent_active_customer_is_low_risk(self):
        result = assess_customer_churn(
            [_activity("FIN-001", 12, REFERENCE_DATE - timedelta(days=5))],
            as_of=REFERENCE_DATE,
        )

        risk = result.risks[0]
        self.assertEqual(risk.risk_level, "Low")
        self.assertLess(risk.risk_score, LOW_RISK_LIMIT)
        self.assertEqual(risk.recency_days, 5)

    def test_inactive_customer_is_high_risk_with_explanations(self):
        result = assess_customer_churn(
            [
                _activity(
                    "FIN-002",
                    1,
                    REFERENCE_DATE - timedelta(days=220),
                    recent=0,
                    earlier=12,
                    failed=4,
                    reversed=2,
                )
            ],
            as_of=REFERENCE_DATE,
        )

        risk = result.risks[0]
        self.assertEqual(risk.risk_level, "High")
        self.assertGreaterEqual(risk.risk_score, MEDIUM_RISK_LIMIT)
        self.assertTrue(risk.factors)
        self.assertTrue(
            any("No activity" in factor for factor in risk.factors)
        )

    def test_customer_without_history_is_high_risk(self):
        result = assess_customer_churn(
            [_activity("FIN-003", 0, None, recent=0, earlier=0)],
            as_of=REFERENCE_DATE,
        )

        risk = result.risks[0]
        self.assertEqual(risk.risk_level, "High")
        self.assertIsNone(risk.recency_days)
        self.assertIn("No recorded transaction activity", risk.factors)

    def test_assessment_is_sorted_and_validates_dates_and_counts(self):
        rows = [
            _activity("FIN-001", 10, REFERENCE_DATE - timedelta(days=10)),
            _activity(
                "FIN-002",
                1,
                REFERENCE_DATE - timedelta(days=100),
                recent=1,
                earlier=10,
            ),
        ]
        result = assess_customer_churn(rows, as_of=REFERENCE_DATE)

        self.assertGreaterEqual(
            result.risks[0].risk_score,
            result.risks[1].risk_score,
        )
        with self.assertRaisesRegex(ValueError, "timezone"):
            assess_customer_churn(
                [_activity("FIN-001", 1, REFERENCE_DATE)],
                as_of=datetime(2026, 12, 1),
            )
        with self.assertRaisesRegex(ValueError, "cannot be negative"):
            assess_customer_churn(
                [{**_activity("FIN-001", 1, REFERENCE_DATE), "failed_count": -1}],
                as_of=REFERENCE_DATE,
            )


if __name__ == "__main__":
    unittest.main()
