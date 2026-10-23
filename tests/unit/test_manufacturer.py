import unittest
from fastapi.testclient import TestClient
from backend.main import app
from backend.storage import registry


class TestManufacturerPortalBackend(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        registry.init_demo_dataset()

    def test_get_registry_stats(self):
        res = self.client.get("/api/v1/registry/stats")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertIn("total_products", data)
        self.assertIn("total_batches", data)
        self.assertIn("total_qr_codes", data)
        self.assertIn("incomplete_batches", data)
        self.assertIn("recalled_batches", data)
        self.assertGreaterEqual(data["total_products"], 4)
        self.assertGreaterEqual(data["total_batches"], 4)
        self.assertGreaterEqual(data["recalled_batches"], 1)

    def test_product_registration_success(self):
        payload = {
            "name": "Organic Almond Milk 1L",
            "brand": "NutriPure",
            "category": "BEVERAGES",
            "manufacturer": "NutriPure Organics Pvt Ltd, Mumbai, Maharashtra",
            "ingredients": ["Filtered Water", "Almonds (10%)", "Calcium Carbonate", "Sea Salt"],
            "declared_allergens": ["Tree Nuts (Almonds)"],
            "data_source": "MANUFACTURER_PORTAL",
        }
        res = self.client.post("/api/v1/registry/products", json=payload)
        self.assertEqual(res.status_code, 201)
        data = res.json()
        self.assertTrue(data["product_id"].startswith("PROD-"))
        self.assertEqual(data["name"], payload["name"])
        self.assertEqual(data["brand"], payload["brand"])
        self.assertEqual(data["ingredients"], payload["ingredients"])

        # Fetch product back
        get_res = self.client.get(f"/api/v1/registry/products/{data['product_id']}")
        self.assertEqual(get_res.status_code, 200)
        self.assertEqual(get_res.json()["name"], payload["name"])

    def test_product_registration_validation_failure(self):
        # Empty name and brand should fail validation
        res = self.client.post("/api/v1/registry/products", json={"name": "", "brand": ""})
        self.assertEqual(res.status_code, 422)

    def test_batch_creation_success_and_instant_verification(self):
        # 1. First register a product
        prod_res = self.client.post("/api/v1/registry/products", json={
            "name": "Spiced Foxnuts (Makhana) 100g",
            "brand": "CrunchySnacks",
            "category": "PACKAGED_FOOD",
            "manufacturer": "Snackcraft Ltd, Patna, Bihar",
            "ingredients": ["Foxnuts (Makhana)", "Olive Oil", "Black Salt", "Chili Powder"],
            "declared_allergens": [],
        })
        self.assertEqual(prod_res.status_code, 201)
        product_id = prod_res.json()["product_id"]

        # 2. Create a batch for that product
        batch_payload = {
            "product_id": product_id,
            "batch_number": "CS-MAK-2026-X1",
            "manufacturing_date": "2026-04-01",
            "expiry_declaration": "BEST BEFORE 12 MONTHS FROM MANUFACTURE",
            "notes": "First production run on Line 3",
        }
        batch_res = self.client.post("/api/v1/registry/batches", json=batch_payload)
        self.assertEqual(batch_res.status_code, 201)
        batch_data = batch_res.json()
        self.assertTrue(batch_data["batch_id"].startswith("BATCH-"))
        self.assertTrue(batch_data["qr_identifier"].startswith("FS360-"))
        self.assertIn("qr_image_data_uri", batch_data)

        # 3. Verify that the batch is immediately verifiable by consumers via its QR identifier
        new_qr = batch_data["qr_identifier"]
        verify_res = self.client.get(f"/api/v1/verify/{new_qr}")
        self.assertEqual(verify_res.status_code, 200)
        v_data = verify_res.json()
        self.assertEqual(v_data["verification_status"], "VERIFIED_RECORD")
        self.assertEqual(v_data["product"]["name"], "Spiced Foxnuts (Makhana) 100g")
        self.assertEqual(v_data["batch"]["batch_number"], "CS-MAK-2026-X1")
        self.assertIsNotNone(v_data["expiry_assessment"])
        self.assertEqual(v_data["expiry_assessment"]["state"], "NOT_EXPIRED")

    def test_batch_creation_with_invalid_product_id(self):
        # Trying to create a batch for non-existent product fails with 400
        res = self.client.post("/api/v1/registry/batches", json={
            "product_id": "NON-EXISTENT-PROD-999",
            "batch_number": "BATCH-001",
        })
        self.assertEqual(res.status_code, 400)
        self.assertIn("not found in registry", res.json()["detail"])


if __name__ == "__main__":
    unittest.main()
