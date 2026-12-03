import importlib
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from data.import_synthetic_dataset import import_synthetic_dataset
from database import customer_db, db_connection, transaction_db
from database.audit_db import get_audit_events, record_audit_event
from database.customer_db import (
    create_customer,
    delete_customer,
    update_customer,
)
from database.initialize_db import initialize_database
from database.transaction_db import (
    CURRENCY_MINOR_UNITS,
    TRANSACTION_TYPES,
    create_transaction,
    get_customer_churn_activity,
    get_customer_recommendation_activity,
    get_customer_segmentation_activity,
    get_recommendation_customer_ids,
)
from models.churn_model import assess_customer_churn
from models.recommendation_model import generate_product_recommendations
from models.segmentation_model import build_customer_features, fit_customer_segments
from tools.backup_database import create_backup, restore_backup
from utils.auth import AuthUser


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class IsolatedDatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary_directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temporary_directory.cleanup)
        cls.test_database = Path(cls.temporary_directory.name) / "finova_test.db"
        with patch.object(db_connection, "DATABASE_PATH", cls.test_database):
            initialize_database()
        summary = import_synthetic_dataset(
            PROJECT_ROOT / "data" / "synthetic_customers.csv",
            PROJECT_ROOT / "data" / "synthetic_transactions.csv",
            cls.test_database,
            dry_run=False,
        )
        if summary["status"] != "imported":
            raise RuntimeError("Could not prepare the isolated synthetic test database.")

    def test_customer_and_transaction_changes_are_audited_atomically(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            database_path = Path(temporary_directory) / "finova-audit.db"
            actor = AuthUser("audit-analyst", "", "Analyst")
            with patch.object(db_connection, "DATABASE_PATH", database_path):
                initialize_database()
                with (
                    patch.object(customer_db, "require_role"),
                    patch.object(
                        customer_db,
                        "get_authenticated_user",
                        return_value=actor,
                    ),
                    patch.object(transaction_db, "require_role"),
                    patch.object(
                        transaction_db,
                        "get_authenticated_user",
                        return_value=actor,
                    ),
                ):
                    customer = {
                        "full_name": "Private Test Customer",
                        "email": "private@example.test",
                        "phone": "555-0100",
                        "category": "Retail",
                        "status": "Active",
                    }
                    customer_id = create_customer(customer)
                    update_customer(
                        customer_id,
                        {
                            **customer,
                            "category": "Premium",
                        },
                    )
                    transaction_id = create_transaction(
                        {
                            "customer_id": customer_id,
                            "transaction_type": "Card Payment",
                            "amount_minor_units": 12345,
                            "currency": "USD",
                            "transaction_date": "2026-12-01T10:00:00+00:00",
                            "description": "Sensitive transaction memo",
                            "status": "Completed",
                        }
                    )
                    second_customer_id = create_customer(
                        {
                            **customer,
                            "email": "delete@example.test",
                        }
                    )
                    delete_customer(second_customer_id)

                events = get_audit_events()

            self.assertEqual(
                [event["action"] for event in events],
                [
                    "Delete customer",
                    "Create customer",
                    "Create transaction",
                    "Update customer",
                    "Create customer",
                ],
            )
            self.assertEqual(events[0]["target"], second_customer_id)
            self.assertEqual(events[1]["target"], second_customer_id)
            self.assertEqual(events[2]["target"], transaction_id)
            self.assertEqual(events[3]["target"], customer_id)
            self.assertTrue(
                all(event["username"] == "audit-analyst" for event in events)
            )
            serialized_events = str(events)
            self.assertNotIn("Private Test Customer", serialized_events)
            self.assertNotIn("private@example.test", serialized_events)
            self.assertNotIn("12345", serialized_events)
            self.assertNotIn("Sensitive transaction memo", serialized_events)

    def test_customer_mutation_rolls_back_if_its_audit_event_fails(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            database_path = Path(temporary_directory) / "finova-audit-failure.db"
            actor = AuthUser("audit-analyst", "", "Analyst")
            with patch.object(db_connection, "DATABASE_PATH", database_path):
                initialize_database()
                with closing(db_connection.get_connection()) as connection, connection:
                    connection.execute(
                        """
                        CREATE TRIGGER reject_customer_audit
                        BEFORE INSERT ON audit_events
                        WHEN NEW.action = 'Create customer'
                        BEGIN
                            SELECT RAISE(ABORT, 'audit unavailable');
                        END
                        """
                    )

                with (
                    patch.object(customer_db, "require_role"),
                    patch.object(
                        customer_db,
                        "get_authenticated_user",
                        return_value=actor,
                    ),
                    self.assertRaises(sqlite3.IntegrityError),
                ):
                    create_customer(
                        {
                            "full_name": "Rollback Customer",
                            "email": "rollback@example.test",
                            "phone": "",
                            "category": "Retail",
                            "status": "Active",
                        }
                    )

                with closing(db_connection.get_connection()) as connection:
                    customer_count = connection.execute(
                        "SELECT COUNT(*) FROM customers"
                    ).fetchone()[0]
                    audit_count = connection.execute(
                        "SELECT COUNT(*) FROM audit_events"
                    ).fetchone()[0]

            self.assertEqual(customer_count, 0)
            self.assertEqual(audit_count, 0)

    def test_database_backup_is_integrity_checked_and_restorable(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_path = Path(temporary_directory)
            source_database = temporary_path / "source.db"
            backup_database = temporary_path / "backup.db"
            restored_database = temporary_path / "restored.db"

            with patch.object(db_connection, "DATABASE_PATH", source_database):
                initialize_database()

            create_backup(source_database, backup_database)
            restore_backup(backup_database, restored_database)

            connection = sqlite3.connect(restored_database)
            try:
                integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
                customer_table = connection.execute(
                    "SELECT name FROM sqlite_master "
                    "WHERE type = 'table' AND name = 'customers'"
                ).fetchone()
            finally:
                connection.close()

            self.assertEqual(integrity, "ok")
            self.assertIsNotNone(customer_table)

    def test_audit_events_are_append_only_and_retrievable(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            audit_database = Path(temporary_directory) / "audit.db"
            with patch.object(db_connection, "DATABASE_PATH", audit_database):
                initialize_database()
                record_audit_event(
                    "finova-admin",
                    "Admin",
                    "Create account",
                    "finova-analyst",
                    details="Role=Analyst",
                )

                events = get_audit_events()
                self.assertEqual(len(events), 1)
                self.assertEqual(events[0]["username"], "finova-admin")
                self.assertEqual(events[0]["action"], "Create account")
                self.assertEqual(events[0]["outcome"], "Success")

                connection = sqlite3.connect(audit_database)
                try:
                    with self.assertRaises(sqlite3.IntegrityError):
                        connection.execute(
                            "UPDATE audit_events SET details = 'changed'"
                        )
                    with self.assertRaises(sqlite3.IntegrityError):
                        connection.execute(
                            "DELETE FROM audit_events"
                        )
                finally:
                    connection.close()

    def test_environment_database_override_is_explicit_and_resolves_relative_paths(self):
        with (
            patch.dict(os.environ, {"FINOVA_DATABASE_PATH": "database/finova_test.db"}),
            patch.object(db_connection, "st", SimpleNamespace(secrets={})),
        ):
            self.assertEqual(
                db_connection._resolve_database_path(),
                (PROJECT_ROOT / "database" / "finova_test.db").resolve(),
            )

        with (
            patch.dict(os.environ, {"FINOVA_DATABASE_PATH": ""}),
            patch.object(db_connection, "st", SimpleNamespace(secrets={})),
        ):
            self.assertEqual(
                db_connection._resolve_database_path(),
                (PROJECT_ROOT / "database" / "finova.db").resolve(),
            )

    def test_streamlit_secret_database_path_resolves_relative_paths(self):
        module = importlib.import_module("database.db_connection")
        streamlit_stub = SimpleNamespace(
            secrets={"database": {"path": "runtime/finova.db"}}
        )
        with (
            patch.dict(os.environ, {"FINOVA_DATABASE_PATH": ""}),
            patch.object(module, "st", streamlit_stub),
        ):
            self.assertEqual(
                module._resolve_database_path(),
                (PROJECT_ROOT / "runtime" / "finova.db").resolve(),
            )

    def test_isolated_database_counts_integrity_and_rerun_safety(self):
        self.assertTrue(self.test_database.exists())
        connection = sqlite3.connect(self.test_database)
        try:
            customer_count = connection.execute(
                "SELECT COUNT(*) FROM customers"
            ).fetchone()[0]
            transaction_count = connection.execute(
                "SELECT COUNT(*) FROM transactions"
            ).fetchone()[0]
            synthetic_customer_count = connection.execute(
                "SELECT COUNT(*) FROM customers WHERE customer_id LIKE 'SYN-CUST-%'"
            ).fetchone()[0]
            synthetic_transaction_count = connection.execute(
                "SELECT COUNT(*) FROM transactions WHERE transaction_id LIKE 'SYN-TXN-%'"
            ).fetchone()[0]
            foreign_key_errors = connection.execute(
                "PRAGMA foreign_key_check"
            ).fetchall()
        finally:
            connection.close()

        self.assertEqual(synthetic_customer_count, 500)
        self.assertEqual(synthetic_transaction_count, 10000)
        self.assertEqual(customer_count, 500)
        self.assertEqual(transaction_count, 10000)
        self.assertEqual(foreign_key_errors, [])

        rerun = import_synthetic_dataset(
            PROJECT_ROOT / "data" / "synthetic_customers.csv",
            PROJECT_ROOT / "data" / "synthetic_transactions.csv",
            self.test_database,
            dry_run=False,
        )
        self.assertEqual(rerun["status"], "imported")
        self.assertGreater(rerun["records_skipped"], 0)

    def test_features_and_recommendations_run_for_all_synthetic_customers(self):
        with patch.object(db_connection, "DATABASE_PATH", self.test_database):
            activity_rows = get_customer_segmentation_activity()
            customer_ids = get_recommendation_customer_ids()
            churn_rows = get_customer_churn_activity()

        synthetic_ids = [customer_id for customer_id in customer_ids if customer_id.startswith("SYN-CUST-")]
        self.assertEqual(len(synthetic_ids), 500)

        feature_set = build_customer_features(
            activity_rows,
            CURRENCY_MINOR_UNITS,
            TRANSACTION_TYPES,
            minimum_transactions=3,
        )
        self.assertGreaterEqual(len(feature_set.features), 3)
        segmentation = fit_customer_segments(feature_set, cluster_count=4)
        self.assertEqual(
            segmentation.cluster_summary["customers"].sum(),
            len(feature_set.features),
        )
        for column in segmentation.cluster_summary.columns:
            if column.startswith("average_amount_"):
                self.assertTrue((segmentation.cluster_summary[column] >= 0).all())

        churn_assessment = assess_customer_churn(churn_rows)
        synthetic_churn = [
            risk
            for risk in churn_assessment.risks
            if risk.customer_id.startswith("SYN-CUST-")
        ]
        self.assertEqual(len(synthetic_churn), 500)

        for customer_id in synthetic_ids:
            with patch.object(db_connection, "DATABASE_PATH", self.test_database):
                recommendation_activity = get_customer_recommendation_activity(customer_id)
            result = generate_product_recommendations(recommendation_activity)
            self.assertTrue(isinstance(result.suggestions, tuple))


if __name__ == "__main__":
    unittest.main()
