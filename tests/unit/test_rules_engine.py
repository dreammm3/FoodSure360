from pathlib import Path
import unittest

from backend.services.rules_engine import RulesEngine
from backend.models.schemas import DeclarationItem


class TestRulesEngine(unittest.TestCase):
    def setUp(self):
        self.rules_dir = Path(__file__).resolve().parent.parent.parent / "rules"
        self.engine = RulesEngine(rules_dir=self.rules_dir)

    def test_rules_engine_evaluation_missing_fields(self):
        declarations = {
            "mrp": DeclarationItem(raw_text="Rs. 150", normalized_value=150.0, unit="INR", state="FOUND"),
            "net_quantity": DeclarationItem(raw_text="500 g", normalized_value=500.0, unit="g", state="FOUND"),
            "mfg_date": DeclarationItem(raw_text="01/2026", normalized_value="2026-01-01", state="FOUND"),
        }

        result = self.engine.evaluate(
            session_id="test_sess_001",
            category="packaged_food",
            declarations=declarations,
        )

        self.assertEqual(result.session_id, "test_sess_001")
        self.assertGreater(result.summary["total_rules"], 0)
        self.assertEqual(result.summary["passed_rules"], 3)
        # When mandatory declarations (e.g. MANUFACTURER) are missing, the verdict is INCONCLUSIVE
        self.assertEqual(result.verdict, "INCONCLUSIVE")

    def test_rules_engine_evaluation_fully_compliant(self):
        declarations = {
            "mrp": DeclarationItem(raw_text="Rs. 150", normalized_value=150.0, unit="INR", state="FOUND"),
            "net_quantity": DeclarationItem(raw_text="500 g", normalized_value=500.0, unit="g", state="FOUND"),
            "manufacturer": DeclarationItem(raw_text="FoodSure Ltd", normalized_value="FoodSure Ltd", state="FOUND"),
            "mfg_date": DeclarationItem(raw_text="01/2026", normalized_value="2026-01-01", state="FOUND"),
        }
        measurements = [{
            "field": "TARGET_HEIGHT_MM",
            "value": 2.5,
            "uncertainty": 0.08,
            "unit": "mm",
            "status": "VALID",
        }]

        result = self.engine.evaluate(
            session_id="test_sess_002",
            category="packaged_food",
            declarations=declarations,
            measurements=measurements,
        )

        self.assertEqual(result.verdict, "COMPLIANT")
        self.assertEqual(result.summary["failed_rules"], 0)

    def test_rules_engine_evaluation_non_compliance(self):
        declarations = {
            "mrp": DeclarationItem(raw_text="Rs. 150", normalized_value=150.0, unit="INR", state="FOUND"),
            "net_quantity": DeclarationItem(raw_text="500 g", normalized_value=500.0, unit="g", state="FOUND"),
            "manufacturer": DeclarationItem(raw_text="FoodSure Ltd", normalized_value="FoodSure Ltd", state="FOUND"),
            "mfg_date": DeclarationItem(raw_text="01/2026", normalized_value="2026-01-01", state="FOUND"),
        }
        # Numeral height 1.5mm is below required threshold 2.0mm
        measurements = [{
            "field": "TARGET_HEIGHT_MM",
            "value": 1.5,
            "uncertainty": 0.08,
            "unit": "mm",
            "status": "VALID",
        }]

        result = self.engine.evaluate(
            session_id="test_sess_003",
            category="packaged_food",
            declarations=declarations,
            measurements=measurements,
        )

        self.assertEqual(result.verdict, "POTENTIAL_NON_COMPLIANCE")
        self.assertGreater(result.summary["failed_rules"], 0)


if __name__ == "__main__":
    unittest.main()
