import unittest
from datetime import datetime, timedelta, timezone

from models.high_value_model import identify_high_value_customers


REFERENCE_DATE = datetime(2026, 12, 1, tzinfo=timezone.utc)


class HighValueModelTests(unittest.TestCase):
    def test_ranking_uses_activity_recency_category_and_status(self):
        rows = [
            {
                "customer_id": "SYN-CUST-000001",
                "category": "Business",
                "status": "Active",
                "completed_transaction_count": 40,
                "last_transaction_date": (
                    REFERENCE_DATE - timedelta(days=5)
                ).isoformat(),
            },
            {
                "customer_id": "SYN-CUST-000002",
                "category": "Retail",
                "status": "Inactive",
                "completed_transaction_count": 1,
                "last_transaction_date": None,
            },
        ]

        result = identify_high_value_customers(rows, as_of=REFERENCE_DATE)

        self.assertEqual(result[0].customer_id, "SYN-CUST-000001")
        self.assertEqual(result[0].tier, "High")
        self.assertEqual(result[1].tier, "Low")
        self.assertIn("Business customer category", result[0].factors)

    def test_invalid_profile_and_negative_count_are_rejected(self):
        valid = {
            "customer_id": "SYN-CUST-000001",
            "category": "Retail",
            "status": "Active",
            "completed_transaction_count": 5,
            "last_transaction_date": REFERENCE_DATE.isoformat(),
        }
        with self.assertRaisesRegex(ValueError, "negative"):
            identify_high_value_customers(
                [{**valid, "completed_transaction_count": -1}],
                as_of=REFERENCE_DATE,
            )
        with self.assertRaisesRegex(ValueError, "invalid category"):
            identify_high_value_customers(
                [{**valid, "category": "Unknown"}],
                as_of=REFERENCE_DATE,
            )


if __name__ == "__main__":
    unittest.main()
