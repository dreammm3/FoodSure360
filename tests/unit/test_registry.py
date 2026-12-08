import unittest
from backend.storage import registry
from backend.services import qr_service


class TestRegistryAndIdentifiers(unittest.TestCase):
    def setUp(self):
        # Ensure demo dataset is initialized
        registry.init_demo_dataset()

    def test_demo_dataset_initialization_idempotency(self):
        # Record initial counts
        products_before = len(registry.list_products())
        batches_before = len(registry.list_batches())

        self.assertGreaterEqual(products_before, 4)
        self.assertGreaterEqual(batches_before, 4)

        # Call init_demo_dataset multiple times
        registry.init_demo_dataset(force_reseed=False)
        registry.init_demo_dataset(force_reseed=False)

        products_after = len(registry.list_products())
        batches_after = len(registry.list_batches())

        # No duplicate records must be inserted on multiple starts
        self.assertEqual(products_before, products_after)
        self.assertEqual(batches_before, batches_after)

    def test_demo_records_presence_and_separation(self):
        # 1. Demo Normal Product 1
        p1 = registry.get_product("DEMO-PROD-001")
        self.assertIsNotNone(p1)
        self.assertEqual(p1["name"], "Heritage Rolled Oats")
        self.assertEqual(p1["data_source"], "SIMULATED_DEMO_DATA")

        # Associated Batch 1
        b1 = registry.get_batch("DEMO-BATCH-001")
        self.assertIsNotNone(b1)
        self.assertEqual(b1["product_id"], "DEMO-PROD-001")
        self.assertIn("FS360-", b1["qr_identifier"])

        # 2. Demo Product 2 with different allergens/ingredients
        p2 = registry.get_product("DEMO-PROD-002")
        self.assertIsNotNone(p2)
        self.assertEqual(p2["brand"], "ArtisanBake")
        self.assertIn("Wheat (Gluten)", p2["declared_allergens"])

        # 3. Demo Batch 3 with active simulated recall
        b3 = registry.get_batch("DEMO-BATCH-003")
        self.assertIsNotNone(b3)
        self.assertEqual(b3["recall_status"], "RECALLED_BATCH")
        self.assertIsNotNone(b3["recall_reason"])

        # 4. Demo Product & Batch 4: Incomplete Record
        p4 = registry.get_product("DEMO-PROD-004")
        self.assertIsNotNone(p4)
        self.assertIsNone(p4["manufacturer"])
        self.assertEqual(len(p4["ingredients"]), 0)

        b4 = registry.get_batch("DEMO-BATCH-004")
        self.assertIsNotNone(b4)
        self.assertIsNone(b4["manufacturing_date"])
        self.assertIsNone(b4["expiry_declaration"])

    def test_qr_identifier_generation_uniqueness_and_format(self):
        ids = set()
        for _ in range(50):
            new_id = qr_service.create_unique_qr_identifier()
            is_valid, err = qr_service.validate_identifier_format(new_id)
            self.assertTrue(is_valid, f"Generated ID {new_id} failed format validation: {err}")
            self.assertNotIn(new_id, ids, f"Duplicate identifier generated: {new_id}")
            ids.add(new_id)

    def test_qr_normalization_and_validation(self):
        # Normalization removes whitespace and extracts ID from URLs
        self.assertEqual(qr_service.normalize_identifier("  fs360-q7a2-9k1m-demo  "), "FS360-Q7A2-9K1M-DEMO")
        self.assertEqual(qr_service.normalize_identifier("https://foodsure360.local/verify/FS360-TEST-123"), "FS360-TEST-123")
        self.assertEqual(qr_service.normalize_identifier("FS360:FS360-TEST-123"), "FS360-TEST-123")
        self.assertEqual(qr_service.normalize_identifier("https://foodsure360.local/verify.html?code=FS360-URL-CODE"), "FS360-URL-CODE")
        self.assertEqual(qr_service.normalize_identifier("http://192.168.1.10:8000/verify.html?token=FS360-URL-TOKEN"), "FS360-URL-TOKEN")

    def test_build_verification_url(self):
        url = qr_service.build_verification_url("FS360-TEST-TOKEN", base_url="http://192.168.1.10:8000")
        self.assertEqual(url, "http://192.168.1.10:8000/verify.html?token=FS360-TEST-TOKEN")

        # Handles trailing slashes and raw URL inputs
        url2 = qr_service.build_verification_url("http://localhost:8000/verify.html?token=FS360-TEST-TOKEN", base_url="http://localhost:8000/")
        self.assertEqual(url2, "http://localhost:8000/verify.html?token=FS360-TEST-TOKEN")

        # Invalid formats
        self.assertFalse(qr_service.validate_identifier_format("")[0])
        self.assertFalse(qr_service.validate_identifier_format("AB")[0])  # too short
        self.assertFalse(qr_service.validate_identifier_format("ID$WITH%SPECIAL#CHARS")[0])

    def test_qr_rendering_does_not_mutate_existing_identifier(self):
        batch = registry.get_batch("DEMO-BATCH-001")
        original_qr = batch["qr_identifier"]

        # Call get_batch_qr_code multiple times
        res1 = qr_service.get_batch_qr_code("DEMO-BATCH-001")
        res2 = qr_service.get_batch_qr_code("DEMO-BATCH-001")

        self.assertEqual(res1["qr_identifier"], original_qr)
        self.assertEqual(res2["qr_identifier"], original_qr)
        self.assertTrue(res1["qr_image_data_uri"].startswith("data:image/png;base64,"))


if __name__ == "__main__":
    unittest.main()
