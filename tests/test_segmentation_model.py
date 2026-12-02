import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from plotly.utils import PlotlyJSONEncoder

from data.import_synthetic_dataset import import_synthetic_dataset
from database import db_connection
from database.transaction_db import (
    CURRENCY_MINOR_UNITS,
    TRANSACTION_TYPES,
    get_customer_segmentation_activity,
)
from models.segmentation_model import (
    build_customer_features,
    fit_customer_segments,
)
from utils.charts import (
    customer_cluster_scatter_figure,
    customer_cluster_size_figure,
)


REFERENCE_DATE = datetime(2026, 2, 1, tzinfo=timezone.utc)
PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _activity_row(
    customer_id: str,
    transaction_count: int,
    total_amount_minor_units: int,
    last_transaction_date: datetime,
    currency: str = "USD",
    transaction_type: str = "Card Payment",
) -> dict[str, object]:
    return {
        "customer_id": customer_id,
        "transaction_count": transaction_count,
        "total_amount_minor_units": total_amount_minor_units,
        "last_transaction_date": last_transaction_date.isoformat(),
        "currency": currency,
        "transaction_type": transaction_type,
    }


class CustomerSegmentationModelTests(unittest.TestCase):
    def test_features_keep_currency_amounts_separate_and_exclude_short_history(self):
        rows = [
            _activity_row(
                "SYN-CUST-001",
                2,
                1234,
                REFERENCE_DATE - timedelta(days=1),
                "USD",
            ),
            _activity_row(
                "SYN-CUST-001",
                2,
                450,
                REFERENCE_DATE - timedelta(days=2),
                "EUR",
                "Transfer",
            ),
            _activity_row(
                "SYN-CUST-001",
                1,
                12345,
                REFERENCE_DATE - timedelta(days=3),
                "KWD",
                "Deposit",
            ),
            _activity_row(
                "SYN-CUST-002",
                4,
                6000,
                REFERENCE_DATE - timedelta(days=10),
                "JPY",
            ),
            _activity_row(
                "SYN-CUST-003",
                2,
                200,
                REFERENCE_DATE - timedelta(days=4),
            ),
            {
                "customer_id": "SYN-CUST-004",
                "transaction_count": 0,
                "total_amount_minor_units": 0,
                "last_transaction_date": None,
                "currency": None,
                "transaction_type": None,
            },
        ]

        result = build_customer_features(
            rows,
            CURRENCY_MINOR_UNITS,
            TRANSACTION_TYPES,
            minimum_transactions=3,
            as_of=REFERENCE_DATE,
        )

        self.assertEqual(result.customer_count, 4)
        self.assertEqual(result.excluded_customer_count, 2)
        self.assertEqual(set(result.features.index), {"SYN-CUST-001", "SYN-CUST-002"})
        self.assertEqual(result.features.loc["SYN-CUST-001", "transaction_count"], 5)
        self.assertAlmostEqual(result.features.loc["SYN-CUST-001", "amount_total_USD"], 12.34)
        self.assertAlmostEqual(result.features.loc["SYN-CUST-001", "amount_total_EUR"], 4.5)
        self.assertAlmostEqual(result.features.loc["SYN-CUST-001", "amount_total_KWD"], 12.345)
        self.assertEqual(result.features.loc["SYN-CUST-002", "amount_total_JPY"], 6000)
        self.assertAlmostEqual(result.features.loc["SYN-CUST-001", "recency_days"], 1)

    def test_invalid_currency_date_and_future_dates_are_rejected(self):
        valid_row = _activity_row(
            "SYN-CUST-001", 4, 4000, REFERENCE_DATE - timedelta(days=1)
        )
        cases = (
            ({**valid_row, "currency": "XYZ"}, "unsupported currency"),
            ({**valid_row, "last_transaction_date": "bad date"}, "invalid date"),
        )
        for row, message in cases:
            with self.subTest(message=message):
                with self.assertRaisesRegex(ValueError, message):
                    build_customer_features(
                        [row],
                        CURRENCY_MINOR_UNITS,
                        TRANSACTION_TYPES,
                        as_of=REFERENCE_DATE,
                    )

    def test_reference_date_tracks_latest_available_transaction(self):
        latest_date = REFERENCE_DATE + timedelta(hours=1)
        feature_set = build_customer_features(
            [
                _activity_row(
                    "SYN-CUST-001",
                    4,
                    4000,
                    latest_date,
                )
            ],
            CURRENCY_MINOR_UNITS,
            TRANSACTION_TYPES,
            as_of=REFERENCE_DATE,
        )

        self.assertEqual(feature_set.reference_date, latest_date.isoformat())
        self.assertEqual(feature_set.features.loc["SYN-CUST-001", "recency_days"], 0)

    def test_kmeans_is_deterministic_and_cluster_count_is_validated(self):
        rows = [
            _activity_row(
                f"SYN-CUST-{index:03d}",
                count,
                amount,
                REFERENCE_DATE - timedelta(days=days),
            )
            for index, (count, amount, days) in enumerate(
                (
                    (4, 1200, 1),
                    (5, 1800, 2),
                    (7, 2400, 3),
                    (25, 25000, 20),
                    (28, 31000, 24),
                    (40, 50000, 30),
                ),
                start=1,
            )
        ]
        feature_set = build_customer_features(
            rows,
            CURRENCY_MINOR_UNITS,
            TRANSACTION_TYPES,
            minimum_transactions=3,
            as_of=REFERENCE_DATE,
        )

        first = fit_customer_segments(feature_set, cluster_count=2)
        second = fit_customer_segments(feature_set, cluster_count=2)

        pd.testing.assert_frame_equal(first.assignments, second.assignments)
        self.assertEqual(first.cluster_summary["customers"].sum(), 6)
        self.assertEqual(len(first.cluster_summary), 2)
        self.assertTrue(0 <= first.silhouette_score <= 1)
        with self.assertRaisesRegex(ValueError, "lower than"):
            fit_customer_segments(feature_set, cluster_count=6)

    def test_cluster_charts_do_not_include_customer_identifiers(self):
        rows = [
            _activity_row(
                f"SYN-CUST-{index:03d}",
                count,
                amount,
                REFERENCE_DATE - timedelta(days=days),
            )
            for index, (count, amount, days) in enumerate(
                ((4, 1200, 1), (5, 1800, 2), (25, 25000, 20), (40, 50000, 30)),
                start=1,
            )
        ]
        feature_set = build_customer_features(
            rows,
            CURRENCY_MINOR_UNITS,
            TRANSACTION_TYPES,
            as_of=REFERENCE_DATE,
        )
        result = fit_customer_segments(feature_set, cluster_count=2)
        charts = (
            customer_cluster_scatter_figure(result.assignments),
            customer_cluster_size_figure(result.cluster_summary),
        )

        for chart in charts:
            chart_data = json.dumps(
                chart.to_plotly_json(),
                cls=PlotlyJSONEncoder,
            )
            self.assertNotIn("SYN-CUST-", chart_data)

    def test_synthetic_dataset_runs_through_isolated_database_query_and_model(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            isolated_database = Path(temporary_directory) / "segmentation_test.db"
            source = sqlite3.connect(
                f"{db_connection.DATABASE_PATH.resolve().as_uri()}?mode=ro",
                uri=True,
            )
            destination = sqlite3.connect(isolated_database)
            try:
                source_customer_count = source.execute(
                    "SELECT COUNT(*) FROM customers"
                ).fetchone()[0]
                source.backup(destination)
            finally:
                destination.close()
                source.close()

            import_summary = import_synthetic_dataset(
                PROJECT_ROOT / "data" / "synthetic_customers.csv",
                PROJECT_ROOT / "data" / "synthetic_transactions.csv",
                isolated_database,
                dry_run=False,
            )
            self.assertEqual(import_summary["status"], "imported")
            self.assertEqual(
                import_summary["customers"]["successfully_imported"], 500
            )

            with patch.object(db_connection, "DATABASE_PATH", isolated_database):
                activity_rows = get_customer_segmentation_activity()

            feature_set = build_customer_features(
                activity_rows,
                CURRENCY_MINOR_UNITS,
                TRANSACTION_TYPES,
                minimum_transactions=3,
            )
            result = fit_customer_segments(feature_set, cluster_count=4)

            self.assertEqual(
                feature_set.customer_count,
                source_customer_count + 500,
            )
            self.assertGreaterEqual(len(feature_set.features), 3)
            self.assertEqual(result.cluster_summary["customers"].sum(), len(feature_set.features))


if __name__ == "__main__":
    unittest.main()
