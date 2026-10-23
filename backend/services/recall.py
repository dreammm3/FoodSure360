"""FoodSure 360 — Recall and Traceability Lookup Service.

Rules:
- Matches on product AND batch identifiers (not solely product name).
- Returns RECALLED_BATCH when matching simulated recall exists.
- Returns NO_MATCHING_RECALL only when lookup succeeds and simulated dataset was checked.
- Returns INCONCLUSIVE when identifiers are insufficient.
- Returns UNKNOWN on lookup failures (never assumes safe on error).
- Clearly labelled as SIMULATED_DEMO_DATA; does not claim official database queries.
"""
from __future__ import annotations

import logging
from typing import Optional

try:
    from backend.models.schemas import RecallInfo, RecallStatus
    from backend.storage import registry
except ImportError:
    from models.schemas import RecallInfo, RecallStatus
    from storage import registry

logger = logging.getLogger("foodsure.recall")


def check_recall(
    product_id: Optional[str],
    batch_id: Optional[str] = None,
    batch_number: Optional[str] = None,
) -> RecallInfo:
    """Evaluate recall status for a specific product and batch record."""
    if not product_id:
        return RecallInfo(
            status=RecallStatus.INCONCLUSIVE.value,
            reason="Insufficient product identification to perform recall check.",
            data_source="SIMULATED_DEMO_DATA",
        )

    try:
        matches = registry.get_recalls_for_batch(
            product_id=product_id,
            batch_id=batch_id,
            batch_number=batch_number,
        )
        if matches:
            primary = matches[0]
            return RecallInfo(
                status=RecallStatus.RECALLED_BATCH.value,
                reason=primary.get("reason", "Simulated active batch recall advisory."),
                data_source="SIMULATED_DEMO_DATA",
            )
        return RecallInfo(
            status=RecallStatus.NO_MATCHING_RECALL.value,
            reason=None,
            data_source="SIMULATED_DEMO_DATA",
        )
    except Exception as exc:
        logger.error("Recall lookup failure: %s", exc)
        return RecallInfo(
            status=RecallStatus.UNKNOWN.value,
            reason="Simulated recall repository lookup failed. Status cannot be verified.",
            data_source="SIMULATED_DEMO_DATA",
        )
