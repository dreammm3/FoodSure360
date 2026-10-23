import unittest
from unittest.mock import patch, MagicMock
import numpy as np
from backend.services import ocr, quality


class TestOCRService(unittest.TestCase):
    def setUp(self):
        ocr.reset_engine_for_testing()

    def tearDown(self):
        ocr.reset_engine_for_testing()

    def test_lazy_initialization_and_engine_reuse(self):
        # 1. Engine should start uninitialized
        self.assertFalse(ocr.is_engine_initialized())

        mock_engine = MagicMock()
        mock_engine.predict.return_value = []

        with patch("paddleocr.PaddleOCR", return_value=mock_engine) as mock_cls:
            # 2. Lazy init on first call
            engine1 = ocr.get_ocr_engine()
            self.assertTrue(ocr.is_engine_initialized())
            self.assertEqual(mock_cls.call_count, 1)

            # 3. Engine reuse across requests (do NOT instantiate a new engine)
            engine2 = ocr.get_ocr_engine()
            self.assertIs(engine1, engine2)
            self.assertEqual(mock_cls.call_count, 1)

    def test_timing_instrumentation_monotonic(self):
        mock_engine = MagicMock()
        mock_engine.predict.return_value = [
            {
                "rec_texts": ["Net Weight: 500 g", "MRP Rs. 150"],
                "rec_scores": [0.95, 0.92],
                "rec_polys": [
                    [[10, 10], [100, 10], [100, 30], [10, 30]],
                    [[10, 40], [100, 40], [100, 60], [10, 60]],
                ],
            }
        ]

        dummy_img = np.zeros((100, 100, 3), dtype=np.uint8)
        dummy_bytes = b"fake_jpeg_image_bytes_123"

        with patch("paddleocr.PaddleOCR", return_value=mock_engine):
            with patch("cv2.imdecode", return_value=dummy_img):
                result = ocr.run_ocr(dummy_bytes)

        # Check result schema
        self.assertEqual(result["state"], "DETECTED")
        self.assertIn("Net Weight: 500 g", result["text"])
        self.assertEqual(result["avg_confidence"], 93.5)

        # Check monotonic timing measurements
        timing = ocr.get_last_timing()
        self.assertIsNotNone(timing["init_duration_s"])
        self.assertGreaterEqual(timing["init_duration_s"], 0.0)
        self.assertIsNotNone(timing["infer_duration_s"])
        self.assertGreaterEqual(timing["infer_duration_s"], 0.0)
        self.assertIsNotNone(timing["total_duration_s"])
        self.assertGreaterEqual(timing["total_duration_s"], timing["infer_duration_s"])
        self.assertFalse(timing["cached"])

    def test_public_api_schema_does_not_leak_internal_diagnostics(self):
        mock_engine = MagicMock()
        mock_engine.predict.return_value = []
        dummy_img = np.zeros((50, 50, 3), dtype=np.uint8)

        with patch("paddleocr.PaddleOCR", return_value=mock_engine):
            with patch("cv2.imdecode", return_value=dummy_img):
                res = ocr.run_ocr(b"test_image_bytes")

        # Must strictly preserve existing public keys and not expose internal timers
        expected_keys = {"state", "text", "avg_confidence"}
        self.assertEqual(set(res.keys()), expected_keys)
        self.assertNotIn("init_duration_s", res)
        self.assertNotIn("infer_duration_s", res)

    def test_cache_avoids_repeated_ocr_inference_for_same_image(self):
        mock_engine = MagicMock()
        mock_engine.predict.return_value = [
            {
                "rec_texts": ["Sample Product"],
                "rec_scores": [0.98],
                "rec_polys": [[[5, 5], [50, 5], [50, 20], [5, 20]]],
            }
        ]
        dummy_img = np.zeros((100, 100, 3), dtype=np.uint8)
        image_bytes = b"fixed_image_bytes_456"

        with patch("paddleocr.PaddleOCR", return_value=mock_engine):
            with patch("cv2.imdecode", return_value=dummy_img):
                # 1. First call: executes inference
                res1 = ocr.run_ocr(image_bytes)
                self.assertEqual(mock_engine.predict.call_count, 1)
                self.assertFalse(ocr.get_last_timing()["cached"])

                # 2. Second call with same image: must hit cache and NOT call predict again
                res2 = ocr.run_ocr(image_bytes)
                self.assertEqual(mock_engine.predict.call_count, 1)  # Still 1!
                self.assertTrue(ocr.get_last_timing()["cached"])
                self.assertEqual(res1, res2)

    def test_quality_check_supports_both_bytes_and_numpy(self):
        # Create a synthetic sharp image
        sharp_img = np.zeros((200, 200, 3), dtype=np.uint8)
        sharp_img[::10, :] = 150
        sharp_img[:, ::10] = 100

        # Quality check directly on ndarray
        res_np = quality.check_quality(sharp_img)
        self.assertIn("accepted", res_np)
        self.assertIn("metrics", res_np)

        # Quality check on bytes
        import cv2
        _, encoded = cv2.imencode(".jpg", sharp_img)
        res_bytes = quality.check_quality(encoded.tobytes())
        self.assertIn("accepted", res_bytes)
        self.assertIn("metrics", res_bytes)


if __name__ == "__main__":
    unittest.main()
