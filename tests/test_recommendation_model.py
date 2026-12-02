import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from database import transaction_db
from models.recommendation_model import (
    MAX_RECOMMENDATIONS,
    generate_product_recommendations,
)


class ProductRecommendationTests(unittest.TestCase):
    def test_suggestions_explain_supported_transaction_signals(self):
        activity = [
            {"transaction_type": "Card Payment", "transaction_count": 4},
            {"transaction_type": "Direct Debit", "transaction_count": 3},
            {"transaction_type": "Deposit", "transaction_count": 3},
            {"transaction_type": "Transfer", "transaction_count": 1},
        ]

        result = generate_product_recommendations(
            activity,
            maximum_recommendations=MAX_RECOMMENDATIONS,
        )

        self.assertTrue(result.eligible)
        self.assertEqual(result.completed_transaction_count, 11)
        self.assertLessEqual(len(result.suggestions), MAX_RECOMMENDATIONS)
        self.assertTrue(
            any(
                suggestion.product_name == "Payment calendar and reminders"
                for suggestion in result.suggestions
            )
        )
        self.assertTrue(all(suggestion.rationale for suggestion in result.suggestions))

    def test_insufficient_or_empty_history_produces_no_suggestions(self):
        result = generate_product_recommendations(
            [{"transaction_type": "Card Payment", "transaction_count": 2}]
        )
        empty_result = generate_product_recommendations([])

        self.assertFalse(result.eligible)
        self.assertEqual(result.suggestions, ())
        self.assertEqual(empty_result.completed_transaction_count, 0)
        self.assertEqual(empty_result.suggestions, ())

    def test_parameters_and_activity_data_are_validated(self):
        invalid_cases = (
            (
                [{"transaction_type": "Card Payment", "transaction_count": -1}],
                {},
                "cannot be negative",
            ),
            (
                [{"transaction_type": "Unapproved Type", "transaction_count": 1}],
                {},
                "unsupported type",
            ),
            (
                [],
                {"minimum_transactions": 0},
                "between 1 and",
            ),
            (
                [],
                {"maximum_recommendations": MAX_RECOMMENDATIONS + 1},
                "Choose between",
            ),
        )
        for activity, options, message in invalid_cases:
            with self.subTest(message=message):
                with self.assertRaisesRegex(ValueError, message):
                    generate_product_recommendations(activity, **options)

    def test_database_helpers_use_customer_ids_and_parameterized_filtering(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            database_path = Path(temporary_directory) / "recommendations.db"
            connection = sqlite3.connect(database_path)
            connection.executescript(
                """
                CREATE TABLE customers (customer_id TEXT PRIMARY KEY);
                CREATE TABLE transactions (
                    transaction_id TEXT PRIMARY KEY,
                    customer_id TEXT NOT NULL,
                    transaction_type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    FOREIGN KEY (customer_id) REFERENCES customers(customer_id)
                );
                INSERT INTO customers VALUES ('FIN-001');
                INSERT INTO customers VALUES ('FIN-002');
                INSERT INTO transactions VALUES
                    ('TXN-001', 'FIN-001', 'Card Payment', 'Completed');
                INSERT INTO transactions VALUES
                    ('TXN-002', 'FIN-001', 'Card Payment', 'Completed');
                INSERT INTO transactions VALUES
                    ('TXN-003', 'FIN-001', 'Transfer', 'Pending');
                """
            )
            connection.commit()
            connection.close()

            def open_test_connection():
                test_connection = sqlite3.connect(database_path)
                test_connection.row_factory = sqlite3.Row
                return test_connection

            with patch.object(
                transaction_db,
                "get_connection",
                side_effect=open_test_connection,
            ):
                customer_ids = transaction_db.get_recommendation_customer_ids()
                customer_activity = (
                    transaction_db.get_customer_recommendation_activity("FIN-001")
                )
                injection_attempt = (
                    transaction_db.get_customer_recommendation_activity(
                        "' OR 1=1 --"
                    )
                )

        self.assertEqual(customer_ids, ["FIN-001", "FIN-002"])
        self.assertEqual(
            customer_activity,
            [{"transaction_type": "Card Payment", "transaction_count": 2}],
        )
        self.assertEqual(injection_attempt, [])


if __name__ == "__main__":
    unittest.main()
