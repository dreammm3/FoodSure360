import unittest
from datetime import date
from backend.services import verification_service, recall
from backend.models.schemas import VerificationStatus, RecallStatus, ExpiryState
from backend.storage import registry


class TestVerificationService(unittest.TestCase):
    def setUp(self):
        registry.init_demo_dataset()

    def test_verify_normal_product_and_batch_1(self):
        # Demo 1: Whole Grain Oats with Best Before 12 Months
        status_code, resp = verification_service.verify_qr_identifier("FS360-Q7A2-9K1M-DEMO")
        self.assertEqual(status_code, 200)
        self.assertEqual(resp.verification_status, VerificationStatus.VERIFIED_RECORD.value)
        self.assertIsNotNone(resp.product)
        self.assertEqual(resp.product.name, "Heritage Rolled Oats")
        self.assertIsNotNone(resp.batch)
        self.assertEqual(resp.batch.batch_number, "NH-OATS-2026-B101")
        self.assertEqual(resp.recall.status, RecallStatus.NO_MATCHING_RECALL.value)
        self.assertEqual(resp.data_source, "SIMULATED_DEMO_DATA")

        # Expiry assessment reused from backend/services/expiry.py
        self.assertIsNotNone(resp.expiry_assessment)
        self.assertIn("Registered Batch Record", resp.expiry_assessment.explanation)
        self.assertIn("12 months", resp.expiry_assessment.best_before_duration)

        # Disclaimers present
        limitations_text = " ".join(resp.limitations)
        self.assertIn("does not independently establish that a physical package is genuine", limitations_text)
        self.assertIn("do not guarantee food safety", limitations_text)

    def test_verify_product_2_different_allergens(self):
        # Demo 2: Pita Chips with Wheat/Gluten & Sesame allergens
        status_code, resp = verification_service.verify_qr_identifier("FS360-B4X8-3V9P-DEMO")
        self.assertEqual(status_code, 200)
        self.assertEqual(resp.verification_status, VerificationStatus.VERIFIED_RECORD.value)
        self.assertEqual(resp.product.brand, "ArtisanBake")
        self.assertIn("Wheat (Gluten)", resp.product.declared_allergens)
        self.assertEqual(resp.batch.expiry_declaration, "EXP: 2026-11-30")

    def test_verify_recalled_batch_precedence(self):
        # Demo 3: Sunflower Oil with active simulated recall
        status_code, resp = verification_service.verify_qr_identifier("FS360-R3C9-7L2W-RECALL")
        self.assertEqual(status_code, 200)
        # Recall MUST take precedence over verified record
        self.assertEqual(resp.verification_status, VerificationStatus.RECALLED_BATCH.value)
        self.assertEqual(resp.recall.status, RecallStatus.RECALLED_BATCH.value)
        self.assertIn("Potential packaging seal integrity issue", resp.recall.reason)

    def test_verify_incomplete_record(self):
        # Demo 4: Regional Spice with missing mfg, dates, ingredients
        status_code, resp = verification_service.verify_qr_identifier("FS360-I9N2-4M6K-INCOMPLETE")
        self.assertEqual(status_code, 200)
        # Must be flagged as INCOMPLETE_RECORD, not presented as fully verified
        self.assertEqual(resp.verification_status, VerificationStatus.INCOMPLETE_RECORD.value)
        self.assertIsNone(resp.product.manufacturer)
        self.assertEqual(len(resp.product.ingredients), 0)
        self.assertEqual(resp.expiry_assessment.state, ExpiryState.INCONCLUSIVE.value)
        self.assertIn("No manufacturing date or expiry declaration", resp.expiry_assessment.explanation)

    def test_verify_unknown_identifier(self):
        # Demo 5: Unknown code negative test
        status_code, resp = verification_service.verify_qr_identifier("UNKNOWN-XYZ-999")
        self.assertEqual(status_code, 404)
        self.assertEqual(resp.verification_status, VerificationStatus.UNKNOWN_CODE.value)
        self.assertIsNone(resp.product)
        self.assertIsNone(resp.batch)
        self.assertEqual(resp.recall.status, RecallStatus.UNKNOWN.value)

    def test_verify_invalid_identifier_format(self):
        # Special character test
        status_code, resp = verification_service.verify_qr_identifier("INVALID!CODE@999")
        self.assertEqual(status_code, 400)
        self.assertEqual(resp.verification_status, VerificationStatus.UNKNOWN_CODE.value)
        self.assertEqual(resp.recall.status, RecallStatus.INCONCLUSIVE.value)

    def test_recall_service_outcomes(self):
        # 1. Matching recall -> RECALLED_BATCH
        res_recall = recall.check_recall("DEMO-PROD-003", "DEMO-BATCH-003", "SG-OIL-2026-R44")
        self.assertEqual(res_recall.status, RecallStatus.RECALLED_BATCH.value)

        # 2. Lookup with no matching recall -> NO_MATCHING_RECALL
        res_no_recall = recall.check_recall("DEMO-PROD-001", "DEMO-BATCH-001", "NH-OATS-2026-B101")
        self.assertEqual(res_no_recall.status, RecallStatus.NO_MATCHING_RECALL.value)

        # 3. Insufficient identification -> INCONCLUSIVE
        res_insufficient = recall.check_recall(None)
        self.assertEqual(res_insufficient.status, RecallStatus.INCONCLUSIVE.value)

    def test_assess_batch_expiry_expired_date(self):
        # Batch with explicitly expired date
        expired_batch = {
            "batch_id": "TEST-EXP-01",
            "product_id": "DEMO-PROD-001",
            "batch_number": "EXP-BATCH",
            "manufacturing_date": "2020-01-01",
            "expiry_declaration": "EXP: 01/01/2021",
            "qr_identifier": "FS360-TEST-EXPIRED",
        }
        res = verification_service.assess_batch_expiry(expired_batch)
        self.assertEqual(res.state, ExpiryState.EXPIRED.value)
        self.assertIn("EXPIRED", res.explanation)
        self.assertIn("Registered Batch Record", res.explanation)

    def test_assess_batch_expiry_best_before_duration(self):
        # Batch with manufacturing date and best-before duration
        duration_batch = {
            "batch_id": "TEST-DUR-01",
            "product_id": "DEMO-PROD-001",
            "batch_number": "DUR-BATCH",
            "manufacturing_date": "2026-01-01",
            "expiry_declaration": "BEST BEFORE 24 MONTHS FROM MANUFACTURE",
            "qr_identifier": "FS360-TEST-DUR",
        }
        res = verification_service.assess_batch_expiry(duration_batch)
        self.assertEqual(res.state, ExpiryState.NOT_EXPIRED.value)
        self.assertEqual(res.parsed_date, "2028-01-01")

    def test_assess_batch_expiry_missing_dates(self):
        # Batch with no dates
        empty_batch = {
            "batch_id": "TEST-EMPTY-01",
            "product_id": "DEMO-PROD-001",
            "batch_number": "EMPTY-BATCH",
            "manufacturing_date": None,
            "expiry_declaration": None,
            "qr_identifier": "FS360-TEST-EMPTY",
        }
        res = verification_service.assess_batch_expiry(empty_batch)
        self.assertEqual(res.state, ExpiryState.INCONCLUSIVE.value)
        self.assertIn("No manufacturing date or expiry declaration", res.explanation)

    def test_recall_service_failure_handling(self):
        from unittest.mock import patch
        with patch("backend.storage.registry.get_recalls_for_batch", side_effect=RuntimeError("Storage offline")):
            res = recall.check_recall("DEMO-PROD-001", "DEMO-BATCH-001")
            self.assertEqual(res.status, RecallStatus.UNKNOWN.value)
            self.assertIn("lookup failed", res.reason)


if __name__ == "__main__":
    unittest.main()

