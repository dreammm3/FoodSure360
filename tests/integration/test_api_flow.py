import unittest
from fastapi.testclient import TestClient
from backend.main import app


class TestApiFlow(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_create_and_get_session_flow(self):
        # 1. Create Session via API v1
        create_res = self.client.post("/api/v1/sessions", json={"category": "packaged_food"})
        self.assertEqual(create_res.status_code, 201)
        data = create_res.json()
        session_id = data["session_id"]
        self.assertTrue(session_id.startswith("sess_"))

        # 2. Get Session Details
        get_res = self.client.get(f"/api/v1/sessions/{session_id}")
        self.assertEqual(get_res.status_code, 200)
        self.assertEqual(get_res.json()["session_id"], session_id)

        # 3. Evaluate Session
        eval_res = self.client.post(f"/api/v1/sessions/{session_id}/evaluate")
        self.assertEqual(eval_res.status_code, 200)
        self.assertIn("verdict", eval_res.json())

    def test_legacy_frontend_session_flow(self):
        # Test backward-compatible legacy routes used by frontend/assets/app.js
        create_res = self.client.post("/session", json={
            "inspector_id": "INSP-402",
            "location": "Warehouse-East",
            "category": "PACKAGED_FOOD",
            "product_identifier": "Package-Batch-101",
        })
        self.assertEqual(create_res.status_code, 201)
        session_id = create_res.json()["session_id"]

        get_res = self.client.get(f"/session/{session_id}")
        self.assertEqual(get_res.status_code, 200)

        eval_res = self.client.post(f"/session/{session_id}/evaluate")
        self.assertEqual(eval_res.status_code, 200)
        self.assertIn("verdict", eval_res.json())

    def test_upload_photo_api_flow_and_caching(self):
        from unittest.mock import patch
        import numpy as np
        import cv2

        # Create session
        create_res = self.client.post("/api/v1/sessions", json={"category": "packaged_food"})
        session_id = create_res.json()["session_id"]

        # Synthetic well-lit, sharp image
        sharp_img = np.full((300, 300, 3), 120, dtype=np.uint8)
        sharp_img[::10, :] = 200
        sharp_img[1::10, :] = 50
        _, encoded = cv2.imencode(".jpg", sharp_img)
        img_bytes = encoded.tobytes()

        mock_ocr = {
            "state": "DETECTED",
            "text": "Net Weight: 500 g MRP Rs. 150.00",
            "avg_confidence": 95.0,
        }

        with patch("backend.services.ocr.get_ocr_engine"):
            with patch("backend.services.ocr.run_ocr", return_value=mock_ocr) as mock_run:
                # 1. Upload photo
                upload_res = self.client.post(
                    f"/api/v1/sessions/{session_id}/upload",
                    files={"file": ("label.jpg", img_bytes, "image/jpeg")},
                    data={"panel_type": "front"},
                )
                self.assertEqual(upload_res.status_code, 200)
                data = upload_res.json()
                self.assertIn("image_id", data)
                self.assertIn("sha256", data)
                self.assertTrue(data["accepted"])
                self.assertEqual(data["ocr_status"], "DETECTED")
                self.assertEqual(data["extracted_text"], "Net Weight: 500 g MRP Rs. 150.00")
                self.assertIn("mrp", data["extracted_declarations"])
                self.assertIn("net_quantity", data["extracted_declarations"])
                self.assertIn("expiry_assessment", data)

        # 2. Evaluate Session and verify session-level expiry assessment
        eval_res = self.client.post(f"/api/v1/sessions/{session_id}/evaluate")
        self.assertEqual(eval_res.status_code, 200)
        eval_data = eval_res.json()
        self.assertIn("expiry_assessment", eval_data)
        self.assertIn("state", eval_data["expiry_assessment"])

        # 3. Call dedicated expiry endpoint
        expiry_res = self.client.get(f"/api/v1/sessions/{session_id}/expiry")
        self.assertEqual(expiry_res.status_code, 200)
        expiry_data = expiry_res.json()
        self.assertIn("state", expiry_data)
        self.assertIn("explanation", expiry_data)

    def test_multi_image_expiry_evaluation_flow(self):
        from unittest.mock import patch
        import numpy as np
        import cv2

        # Create session
        create_res = self.client.post("/api/v1/sessions", json={"category": "packaged_food"})
        session_id = create_res.json()["session_id"]

        sharp_img = np.full((300, 300, 3), 120, dtype=np.uint8)
        sharp_img[::10, :] = 200
        sharp_img[1::10, :] = 50
        _, encoded = cv2.imencode(".jpg", sharp_img)
        img_bytes = encoded.tobytes()

        front_ocr = {
            "state": "DETECTED",
            "text": "MFD: 01/01/2026 Net Weight: 500 g MRP Rs. 150.00",
            "avg_confidence": 96.0,
        }
        back_ocr = {
            "state": "DETECTED",
            "text": "BEST BEFORE 6 MONTHS FROM MANUFACTURE OR PACKAGING",
            "avg_confidence": 94.0,
        }

        with patch("backend.services.ocr.get_ocr_engine"):
            with patch("backend.services.ocr.run_ocr", side_effect=[front_ocr, back_ocr]):
                # Upload Front (MFG Date)
                res1 = self.client.post(
                    f"/api/v1/sessions/{session_id}/upload",
                    files={"file": ("front.jpg", img_bytes, "image/jpeg")},
                    data={"panel_type": "front"},
                )
                self.assertEqual(res1.status_code, 200)
                # Front panel only has MFG -> Inconclusive
                self.assertEqual(res1.json()["expiry_assessment"]["state"], "INCONCLUSIVE")
                self.assertEqual(res1.json()["expiry_assessment"]["date_type"], "MFG_DATE")

                # Upload Back (Duration statement)
                res2 = self.client.post(
                    f"/api/v1/sessions/{session_id}/upload",
                    files={"file": ("back.jpg", img_bytes, "image/jpeg")},
                    data={"panel_type": "back"},
                )
                self.assertEqual(res2.status_code, 200)

        # Evaluate complete session
        eval_res = self.client.post(f"/api/v1/sessions/{session_id}/evaluate")
        self.assertEqual(eval_res.status_code, 200)
        eval_data = eval_res.json()

        exp = eval_data["expiry_assessment"]
        self.assertEqual(exp["date_type"], "BEST_BEFORE_DURATION")
        self.assertEqual(exp["mfg_date"], "2026-01-01")
        self.assertEqual(exp["parsed_date"], "2026-07-01")
        self.assertIn(exp["state"], ["EXPIRED", "NOT_EXPIRED"])
        self.assertTrue(len(exp["explanation"]) > 10)

        # GET /api/v1/sessions/{session_id}/expiry
        exp_ep_res = self.client.get(f"/api/v1/sessions/{session_id}/expiry")
        self.assertEqual(exp_ep_res.status_code, 200)
        ep_data = exp_ep_res.json()
        self.assertEqual(ep_data["mfg_date"], "2026-01-01")
        self.assertEqual(ep_data["parsed_date"], "2026-07-01")


if __name__ == "__main__":
    unittest.main()

