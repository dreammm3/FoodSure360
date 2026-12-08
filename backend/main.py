"""FastAPI app implementing the endpoints from API_CONTRACT.md and supporting frontend workflows.

Run:
    uvicorn main:app --reload --port 8000
"""
from datetime import datetime, timezone
import logging
from pathlib import Path
import time
from typing import Optional

import cv2
import numpy as np
from fastapi import FastAPI, HTTPException, UploadFile, Form, status, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.concurrency import run_in_threadpool

logger = logging.getLogger("foodsure.api")

try:
    from backend.models.schemas import (
        SessionCreateRequest,
        SessionSaveRequest,
        ComplaintCreateRequest,
        ProductVerificationResponse,
        ComplaintResponse,
        ProductCreateRequest,
        BatchCreateRequest,
        RegistryStatsResponse,
        ProductRecord,
        BatchRecord,
    )
    from backend.services import quality, ocr, declarations, coverage as coverage_service, expiry
    from backend.services import rules_engine, evidence, measurement
    from backend.services import qr_service, verification_service, recall, complaint_service
    from backend.storage import db, registry
except ImportError:
    from models.schemas import (
        SessionCreateRequest,
        SessionSaveRequest,
        ComplaintCreateRequest,
        ProductVerificationResponse,
        ComplaintResponse,
        ProductCreateRequest,
        BatchCreateRequest,
        RegistryStatsResponse,
        ProductRecord,
        BatchRecord,
    )
    from services import quality, ocr, declarations, coverage as coverage_service, expiry
    from services import rules_engine, evidence, measurement
    from services import qr_service, verification_service, recall, complaint_service
    from storage import db, registry

app = FastAPI(
    title="FoodSure 360 / LegalMetrology.AI Platform",
    description="Inspection intelligence platform for packaged commodities and food label verification.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def add_no_cache_headers_for_assets(request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path.startswith("/assets") or path.endswith(".html") or path.endswith(".css") or path.endswith(".js"):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response

UPLOADS_DIR = Path(__file__).resolve().parent / "uploads"
UPLOADS_DIR.mkdir(exist_ok=True)


# ============================================================================
# Core Inspection Handlers
# ============================================================================

async def _create_session_handler(payload: SessionCreateRequest):
    metadata = payload.metadata or {}
    inspector_id = payload.inspector_id or metadata.get("inspector_id", "INSP-402")
    location = payload.location or metadata.get("location", "Field Inspection")
    product_identifier = payload.product_identifier or metadata.get("product_name_hint", "Package-Batch-101")

    session = db.create_session(
        inspector_id=inspector_id,
        location=location,
        category=payload.category,
        product_identifier=product_identifier,
    )
    return {
        "session_id": session["session_id"],
        "category": session["category"],
        "status": session["status"],
        "created_at": session["created_at"],
        "images": [],
        "declarations": {},
        "coverage": {
            "total_required_fields": len(declarations.required_fields_for_category(session["category"])),
            "detected_fields": 0,
            "coverage_percentage": 0.0,
        },
    }


async def _upload_photo_handler(
    session_id: str,
    file: UploadFile,
    view_type: Optional[str] = Form(None),
    panel_type: Optional[str] = Form(None),
):
    t_upload_start = time.perf_counter()
    session = db.get_session(session_id)
    if not session:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Session not found")

    selected_view = (view_type or panel_type or "FRONT").upper()
    image_bytes = await file.read()
    image_id = db.new_id("img")
    image_hash = evidence.hash_bytes(image_bytes)

    # Decode image once in memory for quality check and OCR
    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)

    q = quality.check_quality(img if img is not None else image_bytes)

    # Save uploaded image file to uploads directory
    file_path = UPLOADS_DIR / f"{image_id}.jpg"
    with open(file_path, "wb") as f:
        f.write(image_bytes)

    image_url = f"/session/{session_id}/image/{image_id}"

    record = {
        "view_type": selected_view,
        "quality": q,
        "ocr": None,
        "declarations": None,
        "expiry_assessment": None,
        "hash": image_hash,
        "accepted": q["accepted"],
        "image_url": image_url,
    }

    if q["accepted"]:
        # Offload synchronous, CPU-bound OCR inference to thread pool to keep asyncio event loop unblocked.
        # Run OCR once to obtain both overall recognition result and structured spatial tokens without duplicate inference.
        ocr_result, tokens = await run_in_threadpool(
            ocr.run_ocr_with_tokens,
            image_bytes,
            image_hash=image_hash,
            image_np=img,
        )
        if ocr_result.get("state") == "UNAVAILABLE":
            # OCR engine is not installed or configured
            record["ocr"] = ocr_result
            record["declarations"] = None
            record["expiry_assessment"] = None
            ocr_status = "UNAVAILABLE"
        elif ocr_result.get("state") in ("DETECTED", "UNCLEAR"):
            # Attempt sequence- and geometry-aware structured declaration extraction
            try:
                category = session.get("category", "PACKAGED_FOOD") if isinstance(session, dict) else getattr(session, "category", "PACKAGED_FOOD")
                decl_result = declarations.extract_declarations_structured(
                    tokens,
                    fallback_text=ocr_result.get("text", ""),
                    category=category,
                )
            except Exception as exc:
                logger.warning("[DECLARATION] Structured extraction failed, falling back to flat text: %s", exc)
                decl_result = declarations.extract_declarations(ocr_result["text"])

            ocr_conf = float(ocr_result.get("avg_confidence", 0.0)) / 100.0 if ocr_result.get("avg_confidence") else None
            expiry_result = expiry.assess_expiry(ocr_result["text"], session_declarations=decl_result, ocr_confidence=ocr_conf)
            record["ocr"] = ocr_result
            record["declarations"] = {
                k: (v.model_dump() if hasattr(v, "model_dump") else v.dict()) if hasattr(v, "model_dump") or hasattr(v, "dict") else v
                for k, v in decl_result.items()
            }
            record["expiry_assessment"] = expiry_result.model_dump() if hasattr(expiry_result, "model_dump") else expiry_result.dict()
            ocr_status = ocr_result["state"]
        else:
            record["ocr"] = ocr_result
            record["declarations"] = None
            record["expiry_assessment"] = None
            ocr_status = ocr_result.get("state", "SKIPPED")
    else:
        ocr_status = "SKIPPED"

    db.add_image(session_id, image_id, record)
    t_upload_total = time.perf_counter() - t_upload_start
    logger.info(
        "[UPLOAD] Session %s panel %s uploaded and processed in %.3fs (quality_accepted=%s, ocr_status=%s)",
        session_id,
        selected_view,
        t_upload_total,
        q["accepted"],
        ocr_status,
    )

    return {
        "image_id": image_id,
        "sha256": image_hash,
        "panel_type": selected_view.lower(),
        "accepted": q["accepted"],
        "retake_requested": q["retake_requested"],
        "reason": q["reason"],
        "quality": q,
        "quality_metrics": q["metrics"],
        "ocr_status": ocr_status,
        "extracted_text": record["ocr"]["text"] if record["ocr"] else "",
        "extracted_declarations": record["declarations"] if record["declarations"] else {},
        "expiry_assessment": record["expiry_assessment"],
        "image_url": image_url,
    }


def _evaluate_session_handler(session_id: str, corrected_declarations: dict | None = None):
    session = db.get_session(session_id)
    if not session:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Session not found")

    per_image_declarations = {
        image_id: rec["declarations"]
        for image_id, rec in session["images"].items()
        if rec.get("accepted") and rec.get("declarations")
    }

    # Merge session-level stored corrections with any passed corrections
    active_corrections = dict(session.get("corrected_declarations") or {})
    if corrected_declarations:
        active_corrections.update(corrected_declarations)

    cov_result = coverage_service.build_coverage(session["category"], per_image_declarations, corrected_declarations=active_corrections)
    coverage = cov_result["coverage"]
    missing = coverage_service.missing_evidence_list(coverage)

    # Physical measurements: when no reference dimension / marker exists, record the uncalibrated status
    uncalibrated_meas = measurement.measure_without_reference()
    measurements = [uncalibrated_meas]

    rule_result = rules_engine.evaluate_rules(session["category"], coverage, measurements)

    # FoodSure 360: Session-level expiry assessment across all accepted image evidence
    combined_ocr_texts = [
        rec["ocr"]["text"]
        for rec in session["images"].values()
        if rec.get("accepted") and rec.get("ocr") and rec["ocr"].get("text")
    ]
    combined_text = "\n".join(combined_ocr_texts)
    session_expiry = expiry.assess_expiry(
        combined_text,
        session_declarations=per_image_declarations,
    )

    combined_hash = "sha256:" + "0" * 64
    for rec in session["images"].values():
        combined_hash = evidence.chain_hash(combined_hash, rec["hash"])

    evaluation = {
        "session_id": session_id,
        "coverage": coverage,
        "missing_evidence": missing,
        "measurements": measurements,
        "rule_version": rule_result["rule_version"],
        "summary": rule_result["summary"],
        "findings": rule_result["findings"],
        "rule_results": rule_result["findings"],  # Alias matching API_CONTRACT.md
        "verdict": rule_result["verdict"],
        "verdict_reason": rule_result["verdict_reason"],
        "expiry_assessment": session_expiry.model_dump() if hasattr(session_expiry, "model_dump") else session_expiry.dict(),
        "evidence_hash": combined_hash,
        "audit_hash": combined_hash,  # Alias matching API_CONTRACT.md
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
    }
    db.save_evaluation(session_id, evaluation)
    return evaluation


def _get_session_handler(session_id: str):
    session = db.get_session(session_id)
    if not session:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Session not found")
    return session


def _list_sessions_handler():
    sessions = db.get_all_sessions()
    return [
        {
            "session_id": s["session_id"],
            "product_identifier": s["product_identifier"],
            "category": s["category"],
            "created_at": s["created_at"],
            "image_count": len(s["images"]),
            "verdict": s["last_evaluation"]["verdict"] if s["last_evaluation"] else None,
        }
        for s in sessions
    ]


# ============================================================================
# API v1 Endpoints (per API_CONTRACT.md)
# ============================================================================

@app.post("/api/v1/sessions", status_code=status.HTTP_201_CREATED)
async def api_v1_create_session(payload: SessionCreateRequest):
    return await _create_session_handler(payload)


@app.post("/api/v1/sessions/{session_id}/upload")
@app.post("/api/v1/sessions/{session_id}/photo")
async def api_v1_upload_photo(
    session_id: str,
    file: UploadFile,
    view_type: Optional[str] = Form(None),
    panel_type: Optional[str] = Form(None),
):
    return await _upload_photo_handler(session_id, file, view_type, panel_type)


@app.post("/api/v1/sessions/{session_id}/evaluate")
def api_v1_evaluate_session(session_id: str):
    return _evaluate_session_handler(session_id)


@app.get("/api/v1/sessions/{session_id}")
def api_v1_get_session(session_id: str):
    return _get_session_handler(session_id)


@app.get("/api/v1/sessions")
def api_v1_list_sessions():
    return _list_sessions_handler()


@app.get("/api/v1/health")
def api_v1_health():
    return {"status": "ok", "version": "1.0.0"}


# ============================================================================
# Root / Legacy Aliases (maintains 100% backward compatibility for Frontend UI)
# ============================================================================

@app.post("/sessions", status_code=status.HTTP_201_CREATED)
@app.post("/session", status_code=status.HTTP_201_CREATED)
async def legacy_create_session(payload: SessionCreateRequest):
    return await _create_session_handler(payload)


@app.post("/sessions/{session_id}/upload")
@app.post("/sessions/{session_id}/photo")
@app.post("/session/{session_id}/photo")
async def legacy_upload_photo(
    session_id: str,
    file: UploadFile,
    view_type: Optional[str] = Form(None),
    panel_type: Optional[str] = Form(None),
):
    return await _upload_photo_handler(session_id, file, view_type, panel_type)


@app.post("/sessions/{session_id}/evaluate")
@app.post("/session/{session_id}/evaluate")
def legacy_evaluate_session(session_id: str):
    return _evaluate_session_handler(session_id)


@app.post("/api/v1/sessions/{session_id}/save")
@app.post("/session/{session_id}/save")
def api_save_session(session_id: str, payload: Optional[SessionSaveRequest] = None):
    """Persist and finalize the inspection/verification session record."""
    session = db.get_session(session_id)
    if not session:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Session not found")

    if payload:
        if payload.corrected_declarations is not None:
            session["corrected_declarations"] = payload.corrected_declarations
        if payload.declaration_statuses is not None:
            session["declaration_statuses"] = payload.declaration_statuses
        if payload.product_identifier:
            session["product_identifier"] = payload.product_identifier
        if payload.batch_number:
            session["batch_number"] = payload.batch_number
        if payload.notes:
            session["notes"] = payload.notes

    _evaluate_session_handler(session_id, session.get("corrected_declarations"))
    session = db.get_session(session_id)
    session["status"] = "COMPLETED"
    session["saved_at"] = datetime.now(timezone.utc).isoformat()
    db._persist()
    last_eval = session.get("last_evaluation") or {}
    return {
        "status": "SAVED",
        "session_id": session_id,
        "saved_at": session["saved_at"],
        "message": f"Inspection session {session_id} successfully saved and persisted.",
        "verdict": last_eval.get("verdict", "COMPLETED"),
        "audit_hash": last_eval.get("audit_hash") or last_eval.get("evidence_hash"),
        "coverage": last_eval.get("coverage", {}),
        "corrected_declarations": session.get("corrected_declarations", {}),
        "declaration_statuses": session.get("declaration_statuses", {}),
    }


@app.get("/sessions/{session_id}")
@app.get("/session/{session_id}")
def legacy_get_session(session_id: str):
    return _get_session_handler(session_id)


@app.get("/sessions")
def legacy_list_sessions():
    return _list_sessions_handler()


@app.get("/session/{session_id}/image/{image_id}")
@app.get("/api/v1/sessions/{session_id}/image/{image_id}")
def get_session_image(session_id: str, image_id: str):
    session = db.get_session(session_id)
    if not session:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Session not found")
    if image_id not in session.get("images", {}):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Image not found in session")
    file_path = UPLOADS_DIR / f"{image_id}.jpg"
    if not file_path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Image file not found on disk")
    return FileResponse(file_path, media_type="image/jpeg")


@app.get("/api/v1/sessions/{session_id}/expiry")
@app.get("/session/{session_id}/expiry")
def get_session_expiry(session_id: str):
    session = db.get_session(session_id)
    if not session:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Session not found")
    combined_ocr_texts = [
        rec["ocr"]["text"]
        for rec in session.get("images", {}).values()
        if rec.get("accepted") and rec.get("ocr") and rec["ocr"].get("text")
    ]
    per_image_declarations = {
        image_id: rec["declarations"]
        for image_id, rec in session.get("images", {}).items()
        if rec.get("accepted") and rec.get("declarations")
    }
    assessment = expiry.assess_expiry(
        "\n".join(combined_ocr_texts),
        session_declarations=per_image_declarations,
    )
    return assessment.model_dump() if hasattr(assessment, "model_dump") else assessment.dict()


@app.get("/health")
def health():
    return {"status": "ok"}


# ============================================================================
# FoodSure 360: QR Verification & Batch Traceability Endpoints
# ============================================================================

def _resolve_base_url(request: Request, client_base_url: Optional[str] = None) -> str:
    """Resolve reachable base URL for generating verification QR codes.
    
    Precedence:
    1. Explicit FOODSURE_BASE_URL or BASE_URL environment variable.
    2. Client-provided base_url query parameter (e.g. window.location.origin).
    3. Incoming HTTP request Host / X-Forwarded headers (automatic LAN/proxy detection).
    4. Fallback default: http://localhost:8000.
    """
    configured = qr_service.get_configured_base_url()
    if configured:
        return configured

    if client_base_url and client_base_url.strip():
        return client_base_url.strip().rstrip("/")

    try:
        forwarded_proto = request.headers.get("x-forwarded-proto")
        scheme = forwarded_proto.split(",")[0].strip() if forwarded_proto else request.url.scheme

        forwarded_host = request.headers.get("x-forwarded-host")
        host = forwarded_host.split(",")[0].strip() if forwarded_host else request.headers.get("host")

        if host:
            return f"{scheme}://{host}".rstrip("/")
        if request.base_url:
            return str(request.base_url).rstrip("/")
    except Exception:
        pass

    return "http://localhost:8000"


def _handle_verify(identifier: str):
    status_code, response = verification_service.verify_qr_identifier(identifier)
    data = response.model_dump() if hasattr(response, "model_dump") else response.dict()
    if status_code != 200:
        return JSONResponse(status_code=status_code, content=data)
    return data


@app.get("/api/v1/verify/{identifier}", response_model=ProductVerificationResponse)
@app.get("/verify/{identifier}")
def api_verify_identifier_path(identifier: str):
    """Verify product record, batch traceability, active recalls, and expiry status by QR identifier."""
    return _handle_verify(identifier)


@app.get("/api/v1/verify")
@app.get("/verify")
def api_verify_identifier_query(
    token: Optional[str] = Query(None, description="QR verification token"),
    code: Optional[str] = Query(None, description="QR verification identifier (alias)"),
    id: Optional[str] = Query(None, description="QR verification identifier (alias)"),
):
    """Verify product record by query parameter 'token' (or legacy aliases 'code' / 'id')."""
    ident = token or code or id
    if not ident:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Missing verification token. Supply '?token=FS360-...'")
    return _handle_verify(ident)


@app.get("/api/v1/registry/batches")
@app.get("/registry/batches")
def api_list_registry_batches(
    request: Request,
    base_url: Optional[str] = Query(None, description="Optional reachable base URL override"),
):
    """List registered demonstration batches with their QR identifiers and full verification URLs for UI selection."""
    batches = registry.list_batches()
    effective_base = _resolve_base_url(request, base_url)
    enriched = []
    for b in batches:
        prod = registry.get_product(b.get("product_id", ""))
        qr_data = qr_service.get_batch_qr_code(b["batch_id"], base_url=effective_base)
        item = dict(b)
        item["product_name"] = prod.get("name") if prod else "Unknown Product"
        item["product_brand"] = prod.get("brand") if prod else ""
        item["qr_image_data_uri"] = qr_data.get("qr_image_data_uri") if qr_data else None
        item["qr_payload"] = qr_data.get("qr_payload") if qr_data else None
        item["verification_url"] = qr_data.get("verification_url") if qr_data else None
        enriched.append(item)
    return enriched


@app.get("/api/v1/registry/products")
@app.get("/registry/products")
def api_list_registry_products():
    """List registered products in the prototype registry."""
    return registry.list_products()


@app.post("/api/v1/registry/products", response_model=ProductRecord, status_code=status.HTTP_201_CREATED)
@app.post("/registry/products", response_model=ProductRecord, status_code=status.HTTP_201_CREATED)
def api_create_product(payload: ProductCreateRequest):
    """Register a new product through the Manufacturer Portal."""
    return registry.create_product(
        name=payload.name,
        brand=payload.brand,
        category=payload.category,
        manufacturer=payload.manufacturer,
        ingredients=payload.ingredients,
        declared_allergens=payload.declared_allergens,
        data_source=payload.data_source or "MANUFACTURER_PORTAL",
    )


@app.get("/api/v1/registry/products/{product_id}", response_model=ProductRecord)
@app.get("/registry/products/{product_id}", response_model=ProductRecord)
def api_get_product(product_id: str):
    """Retrieve details for a single registered product."""
    prod = registry.get_product(product_id)
    if not prod:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Product '{product_id}' not found in registry.")
    return prod


@app.post("/api/v1/registry/batches", status_code=status.HTTP_201_CREATED)
@app.post("/registry/batches", status_code=status.HTTP_201_CREATED)
def api_create_batch(
    payload: BatchCreateRequest,
    request: Request,
    base_url: Optional[str] = Query(None, description="Optional reachable base URL override"),
):
    """Create a new batch for an existing product and generate a unique QR identifier."""
    try:
        batch = registry.create_batch(
            product_id=payload.product_id,
            batch_number=payload.batch_number,
            manufacturing_date=payload.manufacturing_date,
            expiry_declaration=payload.expiry_declaration,
            notes=payload.notes,
        )
        effective_base = _resolve_base_url(request, base_url)
        qr_data = qr_service.get_batch_qr_code(batch["batch_id"], base_url=effective_base)
        res = dict(batch)
        res["qr_image_data_uri"] = qr_data.get("qr_image_data_uri") if qr_data else None
        res["qr_payload"] = qr_data.get("qr_payload") if qr_data else None
        res["verification_url"] = qr_data.get("verification_url") if qr_data else None
        return res
    except ValueError as err:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(err))


@app.get("/api/v1/registry/batches/{batch_id}")
@app.get("/registry/batches/{batch_id}")
def api_get_batch(
    batch_id: str,
    request: Request,
    base_url: Optional[str] = Query(None, description="Optional reachable base URL override"),
):
    """Retrieve details for a single registered batch."""
    batch = registry.get_batch(batch_id)
    if not batch:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Batch '{batch_id}' not found in registry.")
    prod = registry.get_product(batch.get("product_id", ""))
    effective_base = _resolve_base_url(request, base_url)
    qr_data = qr_service.get_batch_qr_code(batch_id, base_url=effective_base)
    res = dict(batch)
    res["product"] = prod
    res["qr_image_data_uri"] = qr_data.get("qr_image_data_uri") if qr_data else None
    res["qr_payload"] = qr_data.get("qr_payload") if qr_data else None
    res["verification_url"] = qr_data.get("verification_url") if qr_data else None
    return res


@app.get("/api/v1/registry/stats", response_model=RegistryStatsResponse)
@app.get("/registry/stats", response_model=RegistryStatsResponse)
def api_get_registry_stats():
    """Retrieve aggregate statistics for the Manufacturer Overview dashboard."""
    return registry.get_registry_stats()


@app.get("/api/v1/registry/qr/{batch_id}")
@app.get("/registry/qr/{batch_id}")
def api_get_batch_qr_info(
    batch_id: str,
    request: Request,
    base_url: Optional[str] = Query(None, description="Optional reachable base URL override"),
):
    """Retrieve QR code metadata and base64 Data URI for a registered batch."""
    effective_base = _resolve_base_url(request, base_url)
    qr_info = qr_service.get_batch_qr_code(batch_id, base_url=effective_base)
    if not qr_info:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Batch '{batch_id}' not found in registry")
    return qr_info


@app.get("/api/v1/registry/qr/{batch_id}/image")
@app.get("/registry/qr/{batch_id}/image")
def api_download_batch_qr_image(
    batch_id: str,
    request: Request,
    base_url: Optional[str] = Query(None, description="Optional reachable base URL override"),
):
    """Download PNG QR code image encoding the complete navigable verification URL."""
    batch = registry.get_batch(batch_id)
    if not batch:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Batch '{batch_id}' not found in registry")
    qr_id = batch.get("qr_identifier")
    if not qr_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "QR identifier not assigned to this batch")
    
    effective_base = _resolve_base_url(request, base_url)
    verification_url = qr_service.build_verification_url(qr_id, base_url=effective_base)
    img_bytes = qr_service.render_qr_image_bytes(verification_url)
    return Response(
        content=img_bytes,
        media_type="image/png",
        headers={"Content-Disposition": f'attachment; filename="qr_{batch_id}_{qr_id}.png"'},
    )


# ============================================================================
# FoodSure 360: Complaint Integration Point (Phase 9)
# ============================================================================

@app.post("/api/v1/complaints", response_model=ComplaintResponse)
@app.post("/complaints", response_model=ComplaintResponse)
def api_record_complaint(payload: ComplaintCreateRequest):
    """Prototype complaint integration point. Records grievance details and documents future integration."""
    return complaint_service.record_prototype_complaint(payload)


@app.get("/api/v1/complaints/requirements")
def api_complaint_future_requirements():
    """Document future complaint portal integration requirements."""
    return {
        "status": "DOCUMENTED_REQUIREMENTS",
        "requirements": complaint_service.FUTURE_INTEGRATION_REQUIREMENTS,
    }


# ============================================================================
# Static Files (Frontend UI Mount)
# ============================================================================

import mimetypes
from fastapi.staticfiles import StaticFiles

# On Windows, registry overrides can cause .css to be served as text/plain.
# Explicitly registering standard web MIME types ensures browsers apply stylesheets and scripts.
mimetypes.init()
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("image/svg+xml", ".svg")

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

@app.get("/", include_in_schema=False)
def root_index():
    """Serve the Consumer Verification page at root URL."""
    verify_path = FRONTEND_DIR / "verify.html"
    if verify_path.exists():
        return FileResponse(verify_path)
    return JSONResponse(status_code=404, content={"message": "Frontend verify.html not found"})

if FRONTEND_DIR.exists():
    assets_dir = FRONTEND_DIR / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")