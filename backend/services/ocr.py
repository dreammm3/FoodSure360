"""OCR wrapper — prototype engine: PaddleOCR 3.x.

Sorts detected text top-to-bottom, left-to-right by bounding box position
so declaration extraction sees text in roughly reading order — raw
PaddleOCR order is not guaranteed to match how a human reads the label.

Optimizations:
- Lazy singleton initialization with double-checked thread-safe locking
- Dedicated inference lock preventing concurrent thread contention on the CPU predictor
- High-resolution monotonic clock timing for decode, inference, post-processing, and total
- Console-only duration logging (internal performance metrics hidden from public API response)
- In-memory content-hash caching to avoid redundant OCR on identical images
- Aspect-ratio-preserving downscaling for high-resolution images (phone captures)
  reducing detection feature-map area while keeping original evidence image untouched
"""
import hashlib
import logging
import os
import threading
import time
from typing import Optional, Union
import cv2
import numpy as np

logger = logging.getLogger("foodsure.ocr")
if not logger.handlers:
    _handler = logging.StreamHandler()
    _formatter = logging.Formatter("[%(asctime)s] [%(levelname)s] %(name)s: %(message)s", datefmt="%H:%M:%S")
    _handler.setFormatter(_formatter)
    logger.addHandler(_handler)
logger.setLevel(logging.INFO)

# Maximum dimension (width or height) for OCR inference to balance CPU inference speed and text legibility.
# Phone captures (e.g. 12MP/48MP) are downscaled in memory for OCR without altering the original evidence bytes.
MAX_OCR_SIDE_LEN = 1600

_ocr_engine = None
_engine_lock = threading.Lock()
_infer_lock = threading.Lock()
_engine_init_duration: Optional[float] = None

_ocr_cache: dict[str, dict] = {}
_ocr_tokens_cache: dict[str, list[dict]] = {}
_cache_lock = threading.Lock()
_MAX_CACHE_SIZE = 128

_last_timing: dict = {
    "init_duration_s": None,
    "decode_duration_s": None,
    "infer_duration_s": None,
    "postprocess_duration_s": None,
    "total_duration_s": None,
    "cached": False,
}
_timing_lock = threading.Lock()


def is_mock_ocr_enabled() -> bool:
    """Check if test-only mock OCR is explicitly enabled via environment variable."""
    return os.environ.get("FOODSURE_MOCK_OCR", "").lower() in ("1", "true", "yes")


def is_engine_initialized() -> bool:
    """Check if the PaddleOCR engine singleton is currently instantiated."""
    return _ocr_engine is not None


def reset_engine_for_testing():
    """Reset the engine singleton and cache for testing purposes."""
    global _ocr_engine, _engine_init_duration
    with _engine_lock:
        _ocr_engine = None
        _engine_init_duration = None
    clear_ocr_cache()
    with _timing_lock:
        _last_timing["init_duration_s"] = None
        _last_timing["decode_duration_s"] = None
        _last_timing["infer_duration_s"] = None
        _last_timing["postprocess_duration_s"] = None
        _last_timing["total_duration_s"] = None
        _last_timing["cached"] = False


def clear_ocr_cache():
    """Clear the in-memory OCR result cache."""
    with _cache_lock:
        _ocr_cache.clear()
        _ocr_tokens_cache.clear()


def get_last_timing() -> dict:
    """Retrieve timing measurements of the last OCR operation (for verification/testing)."""
    with _timing_lock:
        return dict(_last_timing)


def get_ocr_engine():
    """Lazily initialize the PaddleOCR engine on first real request and reuse across requests."""
    global _ocr_engine, _engine_init_duration
    if _ocr_engine is not None:
        return _ocr_engine

    with _engine_lock:
        if _ocr_engine is not None:
            return _ocr_engine

        t_start = time.perf_counter()
        try:
            from paddleocr import PaddleOCR
            
            # Prefer PP-OCRv4 mobile model for fast, lightweight CPU inference.
            # Configurable via FOODSURE_OCR_VERSION environment variable.
            ocr_version = os.environ.get("FOODSURE_OCR_VERSION", "PP-OCRv4")
            
            # Bound CPU threads to match high-performance cores on hybrid Intel CPUs (e.g. i5-1235U)
            # preventing thread over-subscription and barrier spin-wait between P-cores and E-cores.
            cpu_threads = int(os.environ.get("FOODSURE_OCR_THREADS", "4"))

            try:
                # enable_mkldnn=False: In PaddlePaddle 2.6+ with the new PIR compiler,
                # the oneDNN (MKL-DNN) execution path raises:
                #   NotImplementedError: ConvertPirAttribute2RuntimeAttribute not support
                #   [pir::ArrayAttribute<pir::DoubleAttribute>]
                # because the PIR attribute converter does not yet implement the MKL-DNN
                # array-of-double attribute type. Disabling MKLDNN routes inference through
                # PaddlePaddle's standard CPU executor which avoids this conversion entirely.
                _ocr_engine = PaddleOCR(
                    use_doc_orientation_classify=False,
                    use_doc_unwarping=False,
                    use_textline_orientation=False,
                    lang="en",
                    ocr_version=ocr_version,
                    enable_mkldnn=False,
                    cpu_threads=cpu_threads,
                    text_det_limit_side_len=960,
                    text_det_limit_type="max",
                    text_recognition_batch_size=16,
                )
            except Exception as init_err:
                logger.warning(
                    "[OCR] Initialization with ocr_version=%s failed (%s). Retrying with default model.",
                    ocr_version,
                    init_err,
                )
                _ocr_engine = PaddleOCR(
                    use_doc_orientation_classify=False,
                    use_doc_unwarping=False,
                    use_textline_orientation=False,
                    lang="en",
                    enable_mkldnn=False,
                    cpu_threads=cpu_threads,
                    text_det_limit_side_len=960,
                    text_det_limit_type="max",
                    text_recognition_batch_size=16,
                )
            _engine_init_duration = time.perf_counter() - t_start
            with _timing_lock:
                _last_timing["init_duration_s"] = _engine_init_duration
            logger.info("[OCR] Engine initialized lazily in %.3fs", _engine_init_duration)
            return _ocr_engine
        except (ImportError, Exception) as e:
            raise RuntimeError(
                "PaddleOCR is not installed or unavailable on this system. "
                "Please install dependencies with: pip install paddlepaddle paddleocr. "
                "For automated testing without PaddleOCR, set the environment variable FOODSURE_MOCK_OCR=1."
            ) from e


def run_ocr_with_tokens(
    image_bytes: bytes,
    image_hash: Optional[str] = None,
    image_np: Optional[np.ndarray] = None,
) -> tuple[dict, list[dict]]:
    """Execute OCR pipeline and return (standard_ocr_result, structured_tokens_list).
    
    Features:
    - Deduplication: Returns cached result if image hash matches a previous run.
    - Concurrency Safety: Serializes engine inference via _infer_lock to prevent CPU thrashing.
    - Aspect-Ratio Preserving Downscaling: Downscales oversized photos in memory for OCR
      to reduce CPU inference time while leaving original evidence image untouched.
    - Timing Instrumentation: Measures decode, inference, and postprocessing with time.perf_counter.
    - Terminal Logging: Logs detailed breakdown without leaking metrics into public API response.
    - Preserves exact public API response structure.
    """
    t_start = time.perf_counter()

    # Strictly opt-in mock OCR mode for test environments
    if is_mock_ocr_enabled():
        t_mock = time.perf_counter() - t_start
        with _timing_lock:
            _last_timing["init_duration_s"] = 0.0
            _last_timing["decode_duration_s"] = 0.0
            _last_timing["infer_duration_s"] = 0.0
            _last_timing["postprocess_duration_s"] = 0.0
            _last_timing["total_duration_s"] = t_mock
            _last_timing["cached"] = False
        mock_result = {
            "state": "DETECTED",
            "text": "Net Weight: 500 g MRP Rs. 150.00 Mfd By: FoodSure Labs Ltd Mfg Date: 01/2026 Country of Origin: India",
            "avg_confidence": 95.0,
            "mock": True,
        }
        mock_tokens = [
            {"text": "Net Weight: 500 g", "x": 10.0, "y": 10.0, "w": 120.0, "h": 20.0, "confidence": 0.95},
            {"text": "MRP Rs. 150.00", "x": 10.0, "y": 35.0, "w": 100.0, "h": 20.0, "confidence": 0.95},
            {"text": "Mfd By: FoodSure Labs Ltd", "x": 10.0, "y": 60.0, "w": 180.0, "h": 20.0, "confidence": 0.95},
            {"text": "Mfg Date: 01/2026", "x": 10.0, "y": 85.0, "w": 120.0, "h": 20.0, "confidence": 0.95},
            {"text": "Country of Origin: India", "x": 10.0, "y": 110.0, "w": 150.0, "h": 20.0, "confidence": 0.95},
        ]
        return mock_result, mock_tokens

    # 1. Content hash computation for caching & deduplication
    if not image_hash and image_bytes:
        image_hash = "sha256:" + hashlib.sha256(image_bytes).hexdigest()

    if image_hash:
        with _cache_lock:
            if image_hash in _ocr_cache:
                cached_res = _ocr_cache[image_hash].copy()
                cached_tokens = [t.copy() for t in _ocr_tokens_cache.get(image_hash, [])]
                t_cached = time.perf_counter() - t_start
                with _timing_lock:
                    _last_timing["init_duration_s"] = _engine_init_duration
                    _last_timing["decode_duration_s"] = 0.0
                    _last_timing["infer_duration_s"] = 0.0
                    _last_timing["postprocess_duration_s"] = 0.0
                    _last_timing["total_duration_s"] = t_cached
                    _last_timing["cached"] = True
                logger.info(
                    "[OCR] Cache hit for image %s in %.4fs (reused %d words, %d tokens)",
                    image_hash[:16],
                    t_cached,
                    len(cached_res.get("text", "").split()),
                    len(cached_tokens),
                )
                return cached_res, cached_tokens

    # 2. Acquire shared OCR engine (lazy singleton reuse)
    try:
        engine = get_ocr_engine()
    except (RuntimeError, Exception) as err:
        t_fail = time.perf_counter() - t_start
        with _timing_lock:
            _last_timing["init_duration_s"] = None
            _last_timing["decode_duration_s"] = None
            _last_timing["infer_duration_s"] = None
            _last_timing["postprocess_duration_s"] = None
            _last_timing["total_duration_s"] = t_fail
            _last_timing["cached"] = False
        return {
            "state": "UNAVAILABLE",
            "text": "",
            "avg_confidence": 0.0,
            "error": str(err),
        }, []

    # 3. Image decoding & OCR preprocessing
    t_decode_start = time.perf_counter()
    if image_np is not None:
        img = image_np
    else:
        arr = np.frombuffer(image_bytes, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)

    if img is None:
        t_decode = time.perf_counter() - t_decode_start
        t_total = time.perf_counter() - t_start
        with _timing_lock:
            _last_timing["init_duration_s"] = _engine_init_duration
            _last_timing["decode_duration_s"] = t_decode
            _last_timing["infer_duration_s"] = None
            _last_timing["postprocess_duration_s"] = None
            _last_timing["total_duration_s"] = t_total
            _last_timing["cached"] = False
        return {"state": "ERROR", "text": "", "avg_confidence": 0.0, "error": "Image could not be decoded"}, []

    # Constrain maximum dimension for CPU inference while strictly preserving aspect ratio.
    # Original image array and evidence hash remain untouched.
    h, w = img.shape[:2]
    max_side = max(h, w)
    if max_side > MAX_OCR_SIDE_LEN:
        scale = MAX_OCR_SIDE_LEN / float(max_side)
        new_w = max(1, int(round(w * scale)))
        new_h = max(1, int(round(h * scale)))
        ocr_img = cv2.resize(img, (new_w, new_h), interpolation=cv2.INTER_AREA)
        scale_factor = scale
    else:
        ocr_img = img
        scale_factor = 1.0

    t_decode = time.perf_counter() - t_decode_start

    # 4. Monotonic timing for OCR inference (serialized under _infer_lock to prevent CPU thread thrashing)
    try:
        with _infer_lock:
            t_infer_start = time.perf_counter()
            results = engine.predict(ocr_img)
            t_infer = time.perf_counter() - t_infer_start
    except Exception as err:
        logger.error("[OCR] Engine inference error: %s", err, exc_info=True)
        t_total = time.perf_counter() - t_start
        with _timing_lock:
            _last_timing["init_duration_s"] = _engine_init_duration
            _last_timing["decode_duration_s"] = t_decode
            _last_timing["infer_duration_s"] = None
            _last_timing["postprocess_duration_s"] = None
            _last_timing["total_duration_s"] = t_total
            _last_timing["cached"] = False
        return {
            "state": "ERROR",
            "text": "",
            "avg_confidence": 0.0,
            "error": f"OCR inference error: {err}",
        }, []

    # 5. Extract bounding boxes and text (post-processing)
    t_post_start = time.perf_counter()
    items = []  # (orig_y, orig_x, orig_w, orig_h, text, confidence)
    for res in results:
        texts = res.get("rec_texts", []) if isinstance(res, dict) else getattr(res, "rec_texts", [])
        scores = res.get("rec_scores", []) if isinstance(res, dict) else getattr(res, "rec_scores", [])
        polys = res.get("rec_polys", []) if isinstance(res, dict) else getattr(res, "rec_polys", [])

        for i, text in enumerate(texts):
            if not text or not text.strip():
                continue
            score = scores[i] if i < len(scores) else 0.0
            if i < len(polys):
                poly = polys[i]
                # Map coordinates back to original unscaled space for consistent line bucketing
                y = float(min(p[1] for p in poly)) / scale_factor
                x = float(min(p[0] for p in poly)) / scale_factor
                max_x = float(max(p[0] for p in poly)) / scale_factor
                max_y = float(max(p[1] for p in poly)) / scale_factor
                w = max(0.0, max_x - x)
                h = max(0.0, max_y - y)
            else:
                y, x, w, h = 0.0, 0.0, 0.0, 0.0
            items.append((y, x, w, h, text.strip(), score))

    # Sort top-to-bottom (rounded to 15px bucket nearby lines in original space), then left-to-right
    items.sort(key=lambda t: (round(t[0] / 15.0), t[1]))

    tokens = [
        {
            "text": t[4],
            "x": round(t[1], 1),
            "y": round(t[0], 1),
            "w": round(t[2], 1),
            "h": round(t[3], 1),
            "confidence": round(t[5], 3),
        }
        for t in items
    ]

    words = [t["text"] for t in tokens]
    confidences = [t["confidence"] * 100 for t in tokens]

    full_text = " ".join(words)
    avg_conf = sum(confidences) / len(confidences) if confidences else 0.0

    if not words:
        state = "NOT_DETECTED"
    elif avg_conf < 50:
        state = "UNCLEAR"
    else:
        state = "DETECTED"

    t_post = time.perf_counter() - t_post_start
    t_total = time.perf_counter() - t_start

    with _timing_lock:
        _last_timing["init_duration_s"] = _engine_init_duration
        _last_timing["decode_duration_s"] = t_decode
        _last_timing["infer_duration_s"] = t_infer
        _last_timing["postprocess_duration_s"] = t_post
        _last_timing["total_duration_s"] = t_total
        _last_timing["cached"] = False

    logger.info(
        "[OCR] Completed in %.3fs (decode=%.3fs, infer=%.3fs, post=%.3fs, words=%d, avg_conf=%.1f%%, state=%s%s)",
        t_total,
        t_decode,
        t_infer,
        t_post,
        len(words),
        avg_conf,
        state,
        f", scaled={scale_factor:.2f}x" if scale_factor < 1.0 else "",
    )

    result = {"state": state, "text": full_text, "avg_confidence": round(avg_conf, 1)}

    # 6. Save in cache
    if image_hash:
        with _cache_lock:
            if len(_ocr_cache) >= _MAX_CACHE_SIZE:
                oldest_key = next(iter(_ocr_cache))
                _ocr_cache.pop(oldest_key, None)
                _ocr_tokens_cache.pop(oldest_key, None)
            _ocr_cache[image_hash] = result.copy()
            _ocr_tokens_cache[image_hash] = [tok.copy() for tok in tokens]

    return result, tokens


def run_ocr(
    image_bytes: bytes,
    image_hash: Optional[str] = None,
    image_np: Optional[np.ndarray] = None,
) -> dict:
    """Execute OCR pipeline on image bytes or pre-decoded numpy array.
    
    Features:
    - Deduplication: Returns cached result if image hash matches a previous run.
    - Concurrency Safety: Serializes engine inference via _infer_lock to prevent CPU thrashing.
    - Aspect-Ratio Preserving Downscaling: Downscales oversized photos in memory for OCR
      to reduce CPU inference time while leaving original evidence image untouched.
    - Timing Instrumentation: Measures decode, inference, and postprocessing with time.perf_counter.
    - Terminal Logging: Logs detailed breakdown without leaking metrics into public API response.
    - Preserves exact public API response structure.
    """
    result, _ = run_ocr_with_tokens(
        image_bytes=image_bytes,
        image_hash=image_hash,
        image_np=image_np,
    )
    return result