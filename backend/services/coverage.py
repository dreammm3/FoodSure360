"""Evidence Coverage Engine — merges declaration extraction results across
ALL images in a session into FOUND / UNCLEAR / MISSING / CONFLICT per field.
"""
import re
from .declarations import required_fields_for_category


def _parse_entry(entry) -> tuple[str, str | None]:
    """Safely extract (state, value) regardless of whether entry is a dict,
    a Pydantic DeclarationItem, or a legacy string-serialized representation."""
    if entry is None:
        return "MISSING", None

    if isinstance(entry, dict):
        state = entry.get("state", "MISSING")
        val = entry.get("value") or entry.get("normalized_value")
        return state, str(val) if val is not None else None

    if hasattr(entry, "state"):
        state = getattr(entry, "state", "MISSING")
        val = getattr(entry, "value", None) or getattr(entry, "normalized_value", None)
        return state, str(val) if val is not None else None

    if isinstance(entry, str):
        # Legacy serialized string from sessions.json: raw_text=... state='FOUND' value='...'
        state = "MISSING"
        if "state='FOUND'" in entry or 'state="FOUND"' in entry:
            state = "FOUND"
        elif "state='UNCLEAR'" in entry or 'state="UNCLEAR"' in entry:
            state = "UNCLEAR"

        val = None
        if state == "FOUND":
            m = re.search(r"\b(?:value|normalized_value)=['\"]([^'\"]*)['\"]", entry)
            if m and m.group(1) != "None":
                val = m.group(1)
            else:
                m_raw = re.search(r"\braw_text=['\"]([^'\"]*)['\"]", entry)
                if m_raw and m_raw.group(1) != "None":
                    val = m_raw.group(1)
        return state, val

    return "MISSING", None


def build_coverage(category: str, per_image_declarations: dict, corrected_declarations: dict | None = None) -> dict:
    required = required_fields_for_category(category)
    coverage = {}
    sources = {}
    corrections = corrected_declarations or {}

    for field in required:
        # Check if user manually corrected or edited this field
        corr_val = corrections.get(field) or corrections.get(field.lower()) or corrections.get(field.upper())
        if corr_val is not None:
            clean_corr = str(corr_val).strip()
            if clean_corr and clean_corr not in ("--", "Not detected", "Not read"):
                coverage[field] = "MANUALLY_CORRECTED"
                sources[field] = {
                    "selected_value": clean_corr,
                    "source_image": "USER_CORRECTION",
                    "selection_reason": "Manually corrected by user / inspector",
                }
                continue

        found_values = []
        any_unclear = False
        for image_id, decls in per_image_declarations.items():
            if not isinstance(decls, dict):
                continue
            entry = decls.get(field) or decls.get(field.lower()) or decls.get(field.upper())
            state, value = _parse_entry(entry)
            if state == "FOUND" and value:
                found_values.append((image_id, value))
            elif state == "UNCLEAR":
                any_unclear = True

        distinct_values = {v for _, v in found_values}

        if len(distinct_values) > 1:
            coverage[field] = "CONFLICT"
            sources[field] = {
                "competing_values": [{"image_id": i, "value": v} for i, v in found_values],
                "selection_reason": "CONFLICT_REQUIRES_REVIEW — values disagree across images",
            }
        elif len(distinct_values) == 1:
            image_id, value = found_values[0]
            coverage[field] = "FOUND"
            sources[field] = {"selected_value": value, "source_image": image_id,
                               "selection_reason": "Only consistent value found"}
        elif any_unclear:
            coverage[field] = "UNCLEAR"
            sources[field] = {"selection_reason": "Low OCR confidence on all candidate images"}
        else:
            coverage[field] = "MISSING"
            sources[field] = {"selection_reason": "Not detected in any session image"}

    return {"coverage": coverage, "sources": sources}


RECOMMENDED_VIEW = {
    "MFG_DATE": "BACK",
    "COUNTRY_OF_ORIGIN": "BACK",
    "MRP": "FRONT",
    "NET_QUANTITY": "FRONT",
    "MANUFACTURER": "BACK",
}


def missing_evidence_list(coverage: dict) -> list:
    out = []
    for field, status in coverage.items():
        if status in ("MISSING", "UNCLEAR"):
            out.append({
                "field": field,
                "recommended_view": RECOMMENDED_VIEW.get(field, "OTHER"),
                "tip": "Move closer, hold steady, avoid glare",
            })
    return out