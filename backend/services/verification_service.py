"""FoodSure 360 — Product Verification and Batch Traceability Service.

Implements the 4 Verification Result States:
1. RECALLED_BATCH: Active recall matching product/batch (takes top precedence).
2. INCOMPLETE_RECORD: Record exists but lacks essential manufacturing, declaration, or date data.
3. VERIFIED_RECORD: Normal verified registry record with batch traceability.
4. UNKNOWN_CODE: Identifier not found in registry.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional, Tuple

try:
    from backend.models.schemas import (
        BatchRecord,
        ExpiryAssessmentResult,
        ExpiryState,
        ProductRecord,
        ProductVerificationResponse,
        RecallInfo,
        RecallStatus,
        VerificationStatus,
    )
    from backend.services import expiry, qr_service, recall
    from backend.storage import registry
except ImportError:
    from models.schemas import (
        BatchRecord,
        ExpiryAssessmentResult,
        ExpiryState,
        ProductRecord,
        ProductVerificationResponse,
        RecallInfo,
        RecallStatus,
        VerificationStatus,
    )
    from services import expiry, qr_service, recall
    from storage import registry

logger = logging.getLogger("foodsure.verification")


STANDARD_LIMITATIONS = [
    "FoodSure 360 verifies records available in its registry.",
    "A matching record does not independently establish that a physical package is genuine or untampered with.",
    "Record verification and expiry assessment do not guarantee food safety.",
    "Declared allergens and date information may be incomplete.",
]


def is_record_incomplete(product: Optional[dict], batch: Optional[dict]) -> bool:
    """Determine whether a product and batch record is incomplete.
    
    A record is considered incomplete if essential declarations such as
    manufacturer/packer, ingredients, and dates are missing.
    """
    if not product or not batch:
        return True

    # Explicit incomplete demo flag or ID check
    if "INCOMPLETE" in batch.get("qr_identifier", "") or "INCOMPLETE" in product.get("product_id", ""):
        return True

    has_mfg_or_packer = bool(product.get("manufacturer"))
    has_ingredients = bool(product.get("ingredients") and len(product["ingredients"]) > 0)
    has_dates = bool(batch.get("manufacturing_date") or batch.get("expiry_declaration"))

    # If all three major consumer declaration areas are missing, mark incomplete
    if not has_mfg_or_packer and not has_ingredients and not has_dates:
        return True

    return False


def assess_batch_expiry(batch: dict) -> ExpiryAssessmentResult:
    """Perform deterministic expiry assessment on registered batch dates.
    
    Reuses backend/services/expiry.py without duplicating calculation logic.
    Distinguishes registered master batch declarations from OCR evidence.
    """
    mfg = batch.get("manufacturing_date")
    decl = batch.get("expiry_declaration")

    if not mfg and not decl:
        return ExpiryAssessmentResult(
            state=ExpiryState.INCONCLUSIVE.value,
            date_type=None,
            extracted_text=None,
            parsed_date=None,
            mfg_date=None,
            explanation="INCONCLUSIVE: No manufacturing date or expiry declaration registered for this batch record.",
            confidence=0.0,
            reference_date=datetime.now(timezone.utc).date().isoformat(),
        )

    # Build declaration text for the existing expiry parser
    parts = []
    if mfg:
        parts.append(f"MFG: {mfg}")
    if decl:
        parts.append(decl)
    text_to_assess = "\n".join(parts)

    res = expiry.assess_expiry(text_to_assess, ocr_confidence=1.0)

    # Prepend note confirming assessment source is registered batch information
    annotated_explanation = f"[Registered Batch Record] {res.explanation}"
    return ExpiryAssessmentResult(
        state=res.state,
        date_type=res.date_type,
        extracted_text=decl or (f"MFG: {mfg}" if mfg else None),
        parsed_date=res.parsed_date,
        mfg_date=res.mfg_date or mfg,
        best_before_duration=res.best_before_duration,
        explanation=annotated_explanation,
        confidence=res.confidence,
        reference_date=res.reference_date,
    )


def verify_qr_identifier(raw_identifier: str) -> Tuple[int, ProductVerificationResponse]:
    """Verify a QR code identifier and return (http_status, response_data)."""
    now_iso = datetime.now(timezone.utc).isoformat()
    norm_id = qr_service.normalize_identifier(raw_identifier)

    # 1. Format validation
    is_valid, err_msg = qr_service.validate_identifier_format(norm_id)
    if not is_valid:
        return 400, ProductVerificationResponse(
            verification_status=VerificationStatus.UNKNOWN_CODE.value,
            product=None,
            batch=None,
            expiry_assessment=None,
            recall=RecallInfo(
                status=RecallStatus.INCONCLUSIVE.value,
                reason=err_msg or "Invalid identifier format.",
                data_source="SIMULATED_DEMO_DATA",
            ),
            data_source="SIMULATED_DEMO_DATA",
            verified_at=now_iso,
            limitations=STANDARD_LIMITATIONS,
        )

    # 2. Look up batch record
    batch = registry.get_batch_by_qr_identifier(norm_id)
    if not batch:
        return 404, ProductVerificationResponse(
            verification_status=VerificationStatus.UNKNOWN_CODE.value,
            product=None,
            batch=None,
            expiry_assessment=None,
            recall=RecallInfo(
                status=RecallStatus.UNKNOWN.value,
                reason=f"Verification identifier '{norm_id}' is not registered in the system.",
                data_source="SIMULATED_DEMO_DATA",
            ),
            data_source="SIMULATED_DEMO_DATA",
            verified_at=now_iso,
            limitations=STANDARD_LIMITATIONS,
        )

    # 3. Look up product record
    product = registry.get_product(batch.get("product_id", ""))

    # 4. Check simulated recall registry
    recall_res = recall.check_recall(
        product_id=batch.get("product_id"),
        batch_id=batch.get("batch_id"),
        batch_number=batch.get("batch_number"),
    )

    # 5. Determine Expiry Assessment (reusing backend/services/expiry.py)
    expiry_res = assess_batch_expiry(batch)

    # 6. Resolve verification result state:
    # Rule: Active recall takes precedence over verified or incomplete state
    is_recalled = (
        recall_res.status == RecallStatus.RECALLED_BATCH.value
        or batch.get("recall_status") == "RECALLED_BATCH"
    )
    if is_recalled:
        verification_status = VerificationStatus.RECALLED_BATCH.value
    elif is_record_incomplete(product, batch):
        verification_status = VerificationStatus.INCOMPLETE_RECORD.value
    else:
        verification_status = VerificationStatus.VERIFIED_RECORD.value

    prod_model = ProductRecord(**product) if product else None
    batch_model = BatchRecord(**batch)

    response = ProductVerificationResponse(
        verification_status=verification_status,
        product=prod_model,
        batch=batch_model,
        expiry_assessment=expiry_res,
        recall=recall_res,
        data_source=batch.get("data_source", "SIMULATED_DEMO_DATA"),
        verified_at=now_iso,
        limitations=STANDARD_LIMITATIONS,
    )
    return 200, response
