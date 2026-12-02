import os
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class FinovaPageLoadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.previous_database = os.environ.get("FINOVA_DATABASE_PATH")
        os.environ["FINOVA_DATABASE_PATH"] = "database/finova_test.db"

    @classmethod
    def tearDownClass(cls):
        if cls.previous_database is None:
            os.environ.pop("FINOVA_DATABASE_PATH", None)
        else:
            os.environ["FINOVA_DATABASE_PATH"] = cls.previous_database

    def test_all_finova_pages_load_without_exceptions(self):
        page_names = (
            "1_Dashboard.py",
            "2_Customer_Management.py",
            "3_Transaction_Analytics.py",
            "4_Churn_Prediction.py",
            "5_Customer_Segmentation.py",
            "6_High_Value_Customers.py",
            "7_Product_Recommendations.py",
            "8_Business_Insights.py",
            "9_About_Finova.py",
            "10_Administration.py",
        )
        for page_name in page_names:
            with self.subTest(page=page_name):
                app = AppTest.from_file(
                    str(PROJECT_ROOT / "pages" / page_name),
                    default_timeout=60,
                ).run()
                self.assertEqual(
                    len(app.exception),
                    0,
                    msg=f"{page_name}: {[str(error.value) for error in app.exception]}",
                )


if __name__ == "__main__":
    unittest.main()
