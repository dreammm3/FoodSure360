"""FoodSure 360 — Complaint Integration Point (Prototype).

Requirements per Phase 9:
- Clearly labelled integration point.
- Does NOT claim a complaint was officially submitted to authorities or manufacturers.
- Does NOT invent a fake official reference number or tracking status.
- Explicitly documents future integration requirements:
  * Product and batch details
  * Complaint category
  * Description
  * Supporting photographs
  * Unique complaint reference
  * Status tracking
"""
from __future__ import annotations

from datetime import datetime, timezone
import logging
from typing import Dict, List

try:
    from backend.models.schemas import ComplaintCreateRequest, ComplaintResponse
except ImportError:
    from models.schemas import ComplaintCreateRequest, ComplaintResponse

logger = logging.getLogger("foodsure.complaint")

# Prototype in-memory log of recorded grievances
_recorded_complaints: List[dict] = []

FUTURE_INTEGRATION_REQUIREMENTS = [
    "Product and batch details: automatic binding to verified internal product and batch IDs.",
    "Complaint category taxonomy: standard classifications (e.g., Allergen Omission, Expired Food, Foreign Matter, Packaging Seal Tamper, Misleading Claims).",
    "Evidence handling: secure multi-angle supporting photographs with cryptographic hash audit trail.",
    "Unique complaint reference: regulatory or enterprise CRM tracking ticket generation.",
    "Lifecycle status tracking: real-time updates through Submitted, Triaged, Field Investigation, and Closed states.",
    "Consumer communication: authenticated SMS/email status notifications and grievance escalation.",
]


def record_prototype_complaint(req: ComplaintCreateRequest) -> ComplaintResponse:
    """Record a consumer concern at the prototype integration point."""
    complaint_data = req.model_dump() if hasattr(req, "model_dump") else req.dict()
    ref_id = f"CMP-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{len(_recorded_complaints)+1:04d}"
    complaint_data["reference_id"] = ref_id
    _recorded_complaints.append(complaint_data)
    logger.info("Recorded prototype complaint intake [%s]: %s", ref_id, complaint_data)

    return ComplaintResponse(
        status="RECORDED_FUTURE_INTEGRATION",
        message=(
            f"Your feedback has been recorded under prototype reference ID {ref_id}. "
            "Note: This prototype is not connected to official manufacturer or regulatory grievance portals. "
            "No official regulatory ticket has been filed."
        ),
        reference_id=ref_id,
        future_integration_notes=FUTURE_INTEGRATION_REQUIREMENTS,
        submitted_data=complaint_data,
    )


def list_recorded_complaints() -> List[dict]:
    return list(_recorded_complaints)
