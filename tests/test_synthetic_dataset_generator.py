import csv
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from data.generate_synthetic_dataset import (
    DEFAULT_CUSTOMER_COUNT,
    DEFAULT_TRANSACTION_COUNT,
    DEFAULT_MONTHS,
    SEED,
    generate_dataset,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIRECTORY = PROJECT_ROOT / "data"


class SyntheticDatasetGeneratorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.output_root = Path(self.temporary_directory.name)

    def _generate(
        self,
        name: str,
        customers: int,
        transactions: int,
        months: int = 12,
        seed: int = SEED,
        overwrite: bool = False,
    ) -> tuple[dict, Path]:
        output_dir = self.output_root / name
        report = generate_dataset(
            overwrite=overwrite,
            customer_count=customers,
            transaction_count=transactions,
            months=months,
            seed=seed,
            output_dir=output_dir,
        )
        return report, output_dir

    def _csv_rows(self, path: Path) -> list[dict[str, str]]:
        with path.open(newline="", encoding="utf-8") as file:
            return list(csv.DictReader(file))

    def test_requested_customer_and_transaction_sizes(self) -> None:
        examples = (
            (10, 50, 12),
            (50, 500, 12),
            (100, 2000, 12),
            (250, 5000, 6),
        )
        for index, (customers, transactions, months) in enumerate(examples):
            with self.subTest(customers=customers, transactions=transactions):
                report, output_dir = self._generate(
                    f"size-{index}", customers, transactions, months
                )
                customer_rows = self._csv_rows(
                    output_dir / "synthetic_customers.csv"
                )
                transaction_rows = self._csv_rows(
                    output_dir / "synthetic_transactions.csv"
                )
                self.assertEqual(len(customer_rows), customers)
                self.assertEqual(len(transaction_rows), transactions)
                self.assertEqual(report["requested_customer_count"], customers)
                self.assertEqual(report["actual_customer_count"], customers)
                self.assertEqual(report["requested_transaction_count"], transactions)
                self.assertEqual(report["actual_transaction_count"], transactions)
                self.assertEqual(report["history_months"], months)
                self.assertTrue(all(report["quality_checks"].values()))
                customer_ids = {row["customer_id"] for row in customer_rows}
                self.assertEqual(len(customer_ids), customers)
                self.assertTrue(
                    all(row["customer_id"] in customer_ids for row in transaction_rows)
                )
                self.assertEqual(
                    len({row["email"] for row in customer_rows}), customers
                )
                self.assertEqual(
                    len({row["transaction_id"] for row in transaction_rows}),
                    transactions,
                )
                if transactions:
                    self.assertGreaterEqual(
                        report["customers_with_no_transactions"], 1
                    )

    def test_zero_transactions_generates_customers_and_empty_transaction_csv(self) -> None:
        report, output_dir = self._generate("zero-transactions", 10, 0, months=6)

        self.assertEqual(report["actual_customer_count"], 10)
        self.assertEqual(report["actual_transaction_count"], 0)
        self.assertEqual(report["customers_with_no_transactions"], 10)
        self.assertIsNone(report["transaction_date_range"]["first_transaction"])
        self.assertEqual(
            len(self._csv_rows(output_dir / "synthetic_customers.csv")), 10
        )
        self.assertEqual(
            self._csv_rows(output_dir / "synthetic_transactions.csv"), []
        )
        self.assertTrue(all(report["quality_checks"].values()))

    def test_generation_limits_and_negative_values_are_rejected(self) -> None:
        invalid_options = (
            (0, 0, 12, "Customer count"),
            (10, -1, 12, "Transaction count"),
            (10, 12001, 12, "Transaction count is too high"),
            (10, 0, 0, "History period"),
        )
        for index, (customers, transactions, months, message) in enumerate(
            invalid_options
        ):
            with self.subTest(customers=customers, transactions=transactions):
                with self.assertRaisesRegex(ValueError, message):
                    self._generate(
                        f"invalid-{index}", customers, transactions, months
                    )

    def test_cli_rejects_invalid_quantities_with_clear_messages(self) -> None:
        script = DATA_DIRECTORY / "generate_synthetic_dataset.py"
        invalid_arguments = (
            (("--customers", "0"), "Customer count must be greater than zero."),
            (("--transactions", "-1"), "Transaction count cannot be negative."),
        )
        for args, message in invalid_arguments:
            with self.subTest(arguments=args):
                result = subprocess.run(
                    [
                        sys.executable,
                        str(script),
                        *args,
                        "--output-dir",
                        str(self.output_root / "invalid-cli"),
                    ],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(result.returncode, 2)
                self.assertIn(message, result.stderr)

    def test_cli_generates_requested_counts_period_and_seed(self) -> None:
        output_dir = self.output_root / "cli-output"
        result = subprocess.run(
            [
                sys.executable,
                str(DATA_DIRECTORY / "generate_synthetic_dataset.py"),
                "--customers",
                "50",
                "--transactions",
                "500",
                "--months",
                "6",
                "--seed",
                "2026",
                "--output-dir",
                str(output_dir),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        report = json.loads(
            (output_dir / "synthetic_dataset_report.json").read_text(
                encoding="utf-8"
            )
        )

        self.assertIn("Customer preview:", result.stdout)
        self.assertEqual(report["requested_customer_count"], 50)
        self.assertEqual(report["actual_customer_count"], 50)
        self.assertEqual(report["requested_transaction_count"], 500)
        self.assertEqual(report["actual_transaction_count"], 500)
        self.assertEqual(report["history_months"], 6)
        self.assertEqual(report["random_seed"], 2026)

    def test_same_seed_and_parameters_produce_identical_files(self) -> None:
        _, first_dir = self._generate("same-seed-a", 50, 500, 6, seed=2026)
        _, second_dir = self._generate("same-seed-b", 50, 500, 6, seed=2026)

        for filename in (
            "synthetic_customers.csv",
            "synthetic_transactions.csv",
            "synthetic_dataset_report.json",
        ):
            self.assertEqual(
                (first_dir / filename).read_bytes(),
                (second_dir / filename).read_bytes(),
            )

    def test_different_seeds_produce_different_synthetic_records(self) -> None:
        _, first_dir = self._generate("seed-a", 50, 500, 6, seed=2026)
        _, second_dir = self._generate("seed-b", 50, 500, 6, seed=2027)

        self.assertNotEqual(
            (first_dir / "synthetic_customers.csv").read_bytes(),
            (second_dir / "synthetic_customers.csv").read_bytes(),
        )
        self.assertNotEqual(
            (first_dir / "synthetic_transactions.csv").read_bytes(),
            (second_dir / "synthetic_transactions.csv").read_bytes(),
        )

    def test_existing_default_dataset_behavior_is_preserved(self) -> None:
        report, output_dir = self._generate(
            "default",
            DEFAULT_CUSTOMER_COUNT,
            DEFAULT_TRANSACTION_COUNT,
            DEFAULT_MONTHS,
        )

        self.assertEqual(report["customer_profile_distribution"], {
            "frequently_active": 75,
            "regular": 200,
            "low_activity": 100,
            "declining_activity": 75,
            "no_recent_activity": 50,
            "inactive_no_transactions": 0,
        })
        for filename in (
            "synthetic_customers.csv",
            "synthetic_transactions.csv",
        ):
            generated_hash = hashlib.sha256(
                (output_dir / filename).read_bytes()
            ).hexdigest()
            existing_hash = hashlib.sha256(
                (DATA_DIRECTORY / filename).read_bytes()
            ).hexdigest()
            self.assertEqual(generated_hash, existing_hash)

    def test_existing_outputs_are_not_replaced_without_flag(self) -> None:
        _, output_dir = self._generate("overwrite-check", 10, 50)
        before = {
            filename: (output_dir / filename).read_bytes()
            for filename in (
                "synthetic_customers.csv",
                "synthetic_transactions.csv",
                "synthetic_dataset_report.json",
            )
        }

        with self.assertRaisesRegex(FileExistsError, "Refusing to overwrite"):
            self._generate("overwrite-check", 10, 50, seed=77)
        self._generate("overwrite-check", 10, 50, seed=77, overwrite=True)

        for filename, contents in before.items():
            self.assertNotEqual((output_dir / filename).read_bytes(), contents)


if __name__ == "__main__":
    unittest.main()
