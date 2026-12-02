import csv
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]

from data.import_synthetic_dataset import import_synthetic_dataset


CUSTOMERS_CSV = PROJECT_ROOT / "data" / "synthetic_customers.csv"
TRANSACTIONS_CSV = PROJECT_ROOT / "data" / "synthetic_transactions.csv"
LIVE_DATABASE = PROJECT_ROOT / "database" / "finova.db"


class SyntheticDatasetImportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.directory = Path(self.temporary_directory.name)
        self.database_path = self.directory / "isolated_finova.db"
        self._copy_live_database_to_isolated_file()
        self.baseline_customers = self._rows_by_id("customers", "customer_id")
        self.baseline_transactions = self._rows_by_id(
            "transactions", "transaction_id"
        )

    def _copy_live_database_to_isolated_file(self) -> None:
        source = sqlite3.connect(
            f"{LIVE_DATABASE.resolve().as_uri()}?mode=ro", uri=True
        )
        destination = sqlite3.connect(self.database_path)
        try:
            source.backup(destination)
        finally:
            destination.close()
            source.close()

    def _rows_by_id(self, table: str, id_column: str) -> dict[str, tuple]:
        connection = sqlite3.connect(self.database_path)
        try:
            rows = connection.execute(
                f"SELECT * FROM {table} ORDER BY {id_column}"
            ).fetchall()
            return {row[0]: tuple(row) for row in rows}
        finally:
            connection.close()

    def _counts(self) -> tuple[int, int]:
        connection = sqlite3.connect(self.database_path)
        try:
            return (
                connection.execute("SELECT COUNT(*) FROM customers").fetchone()[0],
                connection.execute("SELECT COUNT(*) FROM transactions").fetchone()[0],
            )
        finally:
            connection.close()

    def _assert_baseline_rows_unchanged(self) -> None:
        current_customers = self._rows_by_id("customers", "customer_id")
        current_transactions = self._rows_by_id("transactions", "transaction_id")
        for record_id, row in self.baseline_customers.items():
            self.assertEqual(current_customers[record_id], row)
        for record_id, row in self.baseline_transactions.items():
            self.assertEqual(current_transactions[record_id], row)

    def _make_csv_variant(
        self,
        source_path: Path,
        name: str,
        mutate_first: tuple[str, str] | None = None,
        append_duplicate: bool = False,
    ) -> Path:
        with source_path.open(newline="", encoding="utf-8-sig") as source:
            reader = csv.DictReader(source)
            fields = reader.fieldnames
            rows = list(reader)
        self.assertIsNotNone(fields)
        if mutate_first is not None:
            field, value = mutate_first
            rows[0][field] = value
        if append_duplicate:
            rows.append(rows[0].copy())

        output_path = self.directory / name
        with output_path.open("w", newline="", encoding="utf-8") as output:
            writer = csv.DictWriter(output, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        return output_path

    def _run_import(
        self,
        *,
        customers_csv: Path = CUSTOMERS_CSV,
        transactions_csv: Path = TRANSACTIONS_CSV,
        dry_run: bool = True,
    ) -> dict:
        return import_synthetic_dataset(
            customers_csv,
            transactions_csv,
            self.database_path,
            dry_run=dry_run,
        )

    def test_dry_run_validates_without_writing(self) -> None:
        summary = self._run_import(dry_run=True)

        self.assertEqual(summary["status"], "dry_run_passed")
        self.assertEqual(summary["customers"]["would_import"], 500)
        self.assertEqual(summary["transactions"]["would_import"], 10000)
        self.assertEqual(summary["records_successfully_imported"], 0)
        self.assertEqual(
            self._counts(),
            (len(self.baseline_customers), len(self.baseline_transactions)),
        )
        self._assert_baseline_rows_unchanged()

    def test_cli_defaults_to_dry_run_on_isolated_database(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                str(PROJECT_ROOT / "data" / "import_synthetic_dataset.py"),
                "--database",
                str(self.database_path),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        summary = json.loads(result.stdout)

        self.assertEqual(summary["mode"], "dry-run")
        self.assertEqual(summary["status"], "dry_run_passed")
        self.assertEqual(summary["records_successfully_imported"], 0)
        self.assertEqual(
            self._counts(),
            (len(self.baseline_customers), len(self.baseline_transactions)),
        )

    def test_cli_apply_requires_and_honors_explicit_flag(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                str(PROJECT_ROOT / "data" / "import_synthetic_dataset.py"),
                "--apply",
                "--database",
                str(self.database_path),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        summary = json.loads(result.stdout)

        self.assertEqual(summary["mode"], "apply")
        self.assertEqual(summary["status"], "imported")
        self.assertEqual(summary["customers"]["successfully_imported"], 500)
        self.assertEqual(summary["transactions"]["successfully_imported"], 10000)
        self._assert_baseline_rows_unchanged()

    def test_import_and_rerun_are_idempotent(self) -> None:
        first = self._run_import(dry_run=False)

        self.assertEqual(first["status"], "imported")
        self.assertEqual(first["customers"]["successfully_imported"], 500)
        self.assertEqual(first["transactions"]["successfully_imported"], 10000)
        self.assertEqual(
            self._counts(),
            (
                len(self.baseline_customers) + 500,
                len(self.baseline_transactions) + 10000,
            ),
        )
        self._assert_baseline_rows_unchanged()

        second = self._run_import(dry_run=False)
        self.assertEqual(second["status"], "imported")
        self.assertEqual(second["records_successfully_imported"], 0)
        self.assertEqual(second["customers"]["skipped"], 500)
        self.assertEqual(second["transactions"]["skipped"], 10000)
        self.assertEqual(
            self._counts(),
            (
                len(self.baseline_customers) + 500,
                len(self.baseline_transactions) + 10000,
            ),
        )

    def test_exact_duplicate_source_rows_are_skipped(self) -> None:
        customers_path = self._make_csv_variant(
            CUSTOMERS_CSV, "customers_with_duplicate.csv", append_duplicate=True
        )
        transactions_path = self._make_csv_variant(
            TRANSACTIONS_CSV, "transactions_with_duplicate.csv", append_duplicate=True
        )

        summary = self._run_import(
            customers_csv=customers_path,
            transactions_csv=transactions_path,
            dry_run=False,
        )

        self.assertEqual(summary["status"], "imported")
        self.assertEqual(summary["customers"]["skipped"], 1)
        self.assertEqual(summary["transactions"]["skipped"], 1)
        self.assertEqual(summary["customers"]["successfully_imported"], 500)
        self.assertEqual(summary["transactions"]["successfully_imported"], 10000)

    def test_conflicting_duplicate_customer_id_rejects_batch(self) -> None:
        customers_path = self._make_csv_variant(
            CUSTOMERS_CSV,
            "customers_with_conflicting_duplicate.csv",
            append_duplicate=True,
        )
        with customers_path.open(newline="", encoding="utf-8") as file:
            reader = csv.DictReader(file)
            fields = reader.fieldnames
            rows = list(reader)
        rows[-1]["full_name"] = "Different Fictional Name"
        with customers_path.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)

        summary = self._run_import(customers_csv=customers_path, dry_run=False)

        self.assertEqual(summary["status"], "rejected")
        self.assertEqual(summary["customers"]["rejected"], 1)
        self.assertEqual(summary["records_successfully_imported"], 0)
        self.assertEqual(
            self._counts(),
            (len(self.baseline_customers), len(self.baseline_transactions)),
        )

    def test_duplicate_email_and_transaction_id_reject_batches(self) -> None:
        customers_path = self._make_csv_variant(
            CUSTOMERS_CSV,
            "customers_with_duplicate_email.csv",
        )
        with customers_path.open(newline="", encoding="utf-8") as file:
            reader = csv.DictReader(file)
            fields = reader.fieldnames
            rows = list(reader)
        rows[1]["email"] = rows[0]["email"]
        with customers_path.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)

        customer_summary = self._run_import(
            customers_csv=customers_path, dry_run=False
        )
        self.assertEqual(customer_summary["status"], "rejected")
        self.assertTrue(
            any(
                "email" in reason["reason"].casefold()
                for reason in customer_summary["reasons_for_rejection"]
            )
        )

        transactions_path = self._make_csv_variant(
            TRANSACTIONS_CSV,
            "transactions_with_conflicting_duplicate_id.csv",
        )
        with transactions_path.open(newline="", encoding="utf-8") as file:
            reader = csv.DictReader(file)
            fields = reader.fieldnames
            rows = list(reader)
        rows[1]["transaction_id"] = rows[0]["transaction_id"]
        with transactions_path.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)

        transaction_summary = self._run_import(
            transactions_csv=transactions_path, dry_run=False
        )
        self.assertEqual(transaction_summary["status"], "rejected")
        self.assertTrue(
            any(
                "transaction id" in reason["reason"].casefold()
                for reason in transaction_summary["reasons_for_rejection"]
            )
        )
        self.assertEqual(
            self._counts(),
            (len(self.baseline_customers), len(self.baseline_transactions)),
        )

    def test_invalid_customer_reference_is_rejected(self) -> None:
        transactions_path = self._make_csv_variant(
            TRANSACTIONS_CSV,
            "transactions_with_missing_customer.csv",
            mutate_first=("customer_id", "SYN-CUST-999999"),
        )

        summary = self._run_import(transactions_csv=transactions_path, dry_run=False)

        self.assertEqual(summary["status"], "rejected")
        self.assertTrue(
            any(
                "customer" in reason["reason"].casefold()
                for reason in summary["reasons_for_rejection"]
            )
        )
        self.assertEqual(summary["records_successfully_imported"], 0)
        self.assertEqual(
            self._counts(),
            (len(self.baseline_customers), len(self.baseline_transactions)),
        )

    def test_fractional_minor_unit_amount_is_rejected(self) -> None:
        transactions_path = self._make_csv_variant(
            TRANSACTIONS_CSV,
            "transactions_with_invalid_minor_units.csv",
            mutate_first=("amount_minor_units", "10976.1"),
        )

        summary = self._run_import(transactions_csv=transactions_path, dry_run=False)

        self.assertEqual(summary["status"], "rejected")
        self.assertTrue(
            any(
                "minor units" in reason["reason"].casefold()
                for reason in summary["reasons_for_rejection"]
            )
        )
        self.assertEqual(
            self._counts(),
            (len(self.baseline_customers), len(self.baseline_transactions)),
        )

    def test_database_failure_rolls_back_customer_and_transaction_inserts(self) -> None:
        connection = sqlite3.connect(self.database_path)
        try:
            connection.execute(
                """
                CREATE TRIGGER reject_test_transaction
                BEFORE INSERT ON transactions
                WHEN NEW.transaction_id = 'SYN-TXN-00000001'
                BEGIN
                    SELECT RAISE(ABORT, 'forced isolated test failure');
                END
                """
            )
            connection.commit()
        finally:
            connection.close()

        summary = self._run_import(dry_run=False)

        self.assertEqual(summary["status"], "rolled_back")
        self.assertEqual(summary["records_successfully_imported"], 0)
        self.assertEqual(summary["customers"]["rejected"], 500)
        self.assertEqual(summary["transactions"]["rejected"], 10000)
        self.assertEqual(
            self._counts(),
            (len(self.baseline_customers), len(self.baseline_transactions)),
        )
        self._assert_baseline_rows_unchanged()


if __name__ == "__main__":
    unittest.main()
