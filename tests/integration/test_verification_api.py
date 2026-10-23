import unittest
from fastapi.testclient import TestClient
from backend.main import app


class TestVerificationApiFlow(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_verify_endpoint_normal_record(self):
        # 1. API v1 path param
        res = self.client.get("/api/v1/verify/FS360-Q7A2-9K1M-DEMO")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["verification_status"], "VERIFIED_RECORD")
        self.assertEqual(data["product"]["name"], "Heritage Rolled Oats")
        self.assertEqual(data["batch"]["batch_number"], "NH-OATS-2026-B101")
        self.assertEqual(data["recall"]["status"], "NO_MATCHING_RECALL")
        self.assertEqual(data["data_source"], "SIMULATED_DEMO_DATA")
        self.assertIn("expiry_assessment", data)
        self.assertTrue(len(data["limitations"]) > 0)

        # 2. Query parameter endpoint
        res_query = self.client.get("/api/v1/verify?code=FS360-Q7A2-9K1M-DEMO")
        self.assertEqual(res_query.status_code, 200)
        self.assertEqual(res_query.json()["verification_status"], "VERIFIED_RECORD")

        # 3. Root alias
        res_alias = self.client.get("/verify/FS360-Q7A2-9K1M-DEMO")
        self.assertEqual(res_alias.status_code, 200)

    def test_verify_endpoint_recalled_batch(self):
        res = self.client.get("/api/v1/verify/FS360-R3C9-7L2W-RECALL")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["verification_status"], "RECALLED_BATCH")
        self.assertEqual(data["recall"]["status"], "RECALLED_BATCH")
        self.assertIsNotNone(data["recall"]["reason"])

    def test_verify_endpoint_incomplete_record(self):
        res = self.client.get("/api/v1/verify/FS360-I9N2-4M6K-INCOMPLETE")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["verification_status"], "INCOMPLETE_RECORD")
        self.assertIsNone(data["product"]["manufacturer"])
        self.assertEqual(data["expiry_assessment"]["state"], "INCONCLUSIVE")

    def test_verify_endpoint_unknown_identifier(self):
        res = self.client.get("/api/v1/verify/UNKNOWN-CODE-999")
        self.assertEqual(res.status_code, 404)
        data = res.json()
        self.assertEqual(data["verification_status"], "UNKNOWN_CODE")
        self.assertIsNone(data["product"])
        self.assertIsNone(data["batch"])

    def test_verify_endpoint_invalid_format(self):
        res = self.client.get("/api/v1/verify/INVALID!TOKEN")
        self.assertEqual(res.status_code, 400)
        data = res.json()
        self.assertEqual(data["verification_status"], "UNKNOWN_CODE")

    def test_registry_batches_and_products_endpoints(self):
        # Batches
        b_res = self.client.get("/api/v1/registry/batches")
        self.assertEqual(b_res.status_code, 200)
        batches = b_res.json()
        self.assertGreaterEqual(len(batches), 4)
        self.assertIn("qr_identifier", batches[0])
        self.assertIn("product_name", batches[0])

        # Products
        p_res = self.client.get("/api/v1/registry/products")
        self.assertEqual(p_res.status_code, 200)
        products = p_res.json()
        self.assertGreaterEqual(len(products), 4)

    def test_batch_qr_metadata_and_image_download(self):
        # QR Metadata
        meta_res = self.client.get("/api/v1/registry/qr/DEMO-BATCH-001")
        self.assertEqual(meta_res.status_code, 200)
        meta = meta_res.json()
        self.assertEqual(meta["batch_id"], "DEMO-BATCH-001")
        self.assertTrue(meta["qr_image_data_uri"].startswith("data:image/png;base64,"))

        # QR PNG image download
        img_res = self.client.get("/api/v1/registry/qr/DEMO-BATCH-001/image")
        self.assertEqual(img_res.status_code, 200)
        self.assertEqual(img_res.headers["content-type"], "image/png")
        self.assertGreater(len(img_res.content), 100)

    def test_complaint_endpoint_future_integration(self):
        # Submit prototype grievance
        complaint_payload = {
            "product_id": "DEMO-PROD-001",
            "batch_id": "DEMO-BATCH-001",
            "qr_identifier": "FS360-Q7A2-9K1M-DEMO",
            "category": "PACKAGING_DEFECT",
            "description": "Outer seal was torn when received from retail shelf.",
            "consumer_contact": "consumer@example.com",
        }
        c_res = self.client.post("/api/v1/complaints", json=complaint_payload)
        self.assertEqual(c_res.status_code, 200)
        c_data = c_res.json()
        self.assertEqual(c_data["status"], "RECORDED_FUTURE_INTEGRATION")
        self.assertIn("prototype", c_data["message"].lower())
        self.assertIn("future_integration_notes", c_data)
        self.assertGreater(len(c_data["future_integration_notes"]), 0)

        # Requirements documentation endpoint
        req_res = self.client.get("/api/v1/complaints/requirements")
        self.assertEqual(req_res.status_code, 200)
        self.assertIn("requirements", req_res.json())


if __name__ == "__main__":
    unittest.main()
