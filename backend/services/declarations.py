"""Regex-based field extraction from OCR text."""
import re

PATTERNS = {
    "MRP": r"(?:MRP|M\.?R\.?P\.?|MAX(?:IMUM)?\s*RETAIL\s*PRICE)[^0-9₹]{0,15}(?:RS\.?|₹|INR)?\s*([0-9]+(?:\.[0-9]{1,2})?)\b(?!\d)",
    "NET_QUANTITY": r"(?:NET\s*(?:QTY\.?|QUANTITY|WT\.?|WEIGHT|CONTENTS?|VOL\.?|VOLUME)|NETW|NETWT|N\.?W\.?)\b.{0,60}?\b([0-9]+(?:\.[0-9]+)?\s?(?:G|GM|GMS|GRAMS?|KG|KGS|KILOGRAMS?|MG|MGS|ML|MLS|L|LTR|LTRS|LITRES?)\b)",
    "MFG_DATE": r"(?:[MN]FG|MANUFACTURING|PKD|PACKED|PROD(?:UCTION)?)\.?\s*(?:DATE|ON)?\b.{0,120}?\b([0-3]?[0-9](?:[\/\-\.]|\s*)[A-Za-z]{3}(?:[\/\-\.]|\s*)[0-9]{2,4}|[0-3]?[0-9][\/\-\.][0-1]?[0-9][\/\-\.][0-9]{2,4}|[0-1]?[0-9][\/\-\.][0-9]{4})\b",
    "COUNTRY_OF_ORIGIN": r"(?:COUNTRY OF ORIGIN|MADE IN|PRODUCT OF|PRODUCE OF|ORIGIN)[^A-Za-z]{0,15}\s*([A-Za-z ]{3,20})",
    "MANUFACTURER": r"(?:MANUFACTURED\s*(?:AND|&)?\s*(?:PACKED|MARKETED)?\s*BY|MANUFACTURER|MFD\.?(?:\s*(?:AND|&)?\s*(?:PACKED|MARKETED))?\s*BY|MFG\.?(?:\s*(?:AND|&)?\s*(?:PACKED|MARKETED))?\s*BY|MFRD?\.?\s*BY|PACKED\s*(?:AND|&)?\s*(?:MARKETED)?\s*BY|MARKETED\s*BY|PRODUCED\s*BY)\s*[:\-]?\s*([A-Za-z0-9 .,&\n\-]{3,120})",
}

REQUIRED_FIELDS_BY_CATEGORY = {
    "PACKAGED_FOOD": ["MRP", "NET_QUANTITY", "MANUFACTURER", "MFG_DATE", "COUNTRY_OF_ORIGIN"],
}


try:
    from backend.models.schemas import DeclarationItem
    from backend.services.label_associator import associate_labels
except ImportError:
    from models.schemas import DeclarationItem
    from services.label_associator import associate_labels


UNIT_NORMALIZATION: dict[str, str] = {
    # Mass
    "g": "g",
    "gm": "g",
    "gms": "g",
    "gram": "g",
    "grams": "g",
    "kg": "kg",
    "kgs": "kg",
    "kilogram": "kg",
    "kilograms": "kg",
    "mg": "mg",
    "mgs": "mg",
    "milligram": "mg",
    "milligrams": "mg",
    # Volume
    "ml": "ml",
    "mls": "ml",
    "millilitre": "ml",
    "millilitres": "ml",
    "milliliter": "ml",
    "milliliters": "ml",
    "l": "L",
    "ltr": "L",
    "ltrs": "L",
    "litre": "L",
    "litres": "L",
    "liter": "L",
    "liters": "L",
}


def normalize_quantity_value(num_raw: str | float | int, unit_raw: str) -> tuple[float, str, str]:
    """Normalize numeric value and raw unit string to (numeric_float, canonical_unit, formatted_display).

    Examples
    --------
    "50", "g"      -> (50.0, "g", "50 g")
    "200", "g"     -> (200.0, "g", "200 g")
    "1", "kg"      -> (1.0, "kg", "1 kg")
    "500", "ml"    -> (500.0, "ml", "500 ml")
    "1", "L"       -> (1.0, "L", "1 L")
    "250", "GMS"   -> (250.0, "g", "250 g")
    "0.5", "KG"    -> (0.5, "kg", "0.5 kg")
    "750", "ML"    -> (750.0, "ml", "750 ml")
    """
    try:
        val = float(num_raw)
    except (ValueError, TypeError):
        val = 0.0

    clean_unit = unit_raw.strip().lower()
    canonical_unit = UNIT_NORMALIZATION.get(clean_unit, clean_unit)

    if val.is_integer():
        disp_num = str(int(val))
    else:
        disp_num = f"{val:g}"

    display_str = f"{disp_num} {canonical_unit}"
    return val, canonical_unit, display_str


def _extract_net_quantity(text: str) -> tuple[str | None, float | None, str | None, str | None, float, str]:
    """Context-aware extraction of package net quantity from text.

    Distinguishes declared package quantities from nutrition entries (e.g. '7.4 g protein',
    'Energy per 100 g'), serving sizes (e.g. 'Serving Size 25 g'), and unit prices.

    Returns
    -------
    tuple
        (raw_text, numeric_val, canonical_unit, formatted_display, confidence, state)
        where state is 'FOUND', 'UNCLEAR', or 'MISSING'.
    """
    if not text:
        return None, None, None, None, 0.0, "MISSING"

    explicit_pattern = re.compile(
        r"""
        (?:\b|^)
        (?:NET\s*(?:WT\.?|WEIGHT|QTY\.?|QUANTITY|CONTENTS?|VOL\.?|VOLUME)|N\.?W\.?|NETW(?:T)?)\b
        [^0-9\n]{0,35}?
        ([0-9]+(?:\.[0-9]+)?)\s*
        ([A-Za-z]+)\b
        """,
        re.IGNORECASE | re.VERBOSE,
    )

    nutrition_noise_re = re.compile(
        r"\b(PROTEIN|CARBOHYDRATE|CARBS|FAT|SUGAR|SODIUM|CHOLESTEROL|FIBRE|FIBER|ENERGY|KCAL|CALORIES|SERVING|SERVE|PER\s*100|PER\s*G|USP|UNIT\s*PRICE|UNIT\s*SALE)\b",
        re.IGNORECASE,
    )

    matches = list(explicit_pattern.finditer(text))
    candidates = []

    for m in matches:
        num_str = m.group(1).strip()
        unit_str = m.group(2).strip().lower()
        if unit_str not in UNIT_NORMALIZATION:
            continue

        start = max(0, m.start() - 30)
        end = min(len(text), m.end() + 30)
        surrounding = text[start:end]

        if nutrition_noise_re.search(surrounding):
            matched_segment = m.group(0)
            if not re.search(r"\b(?:NET\s*(?:WT|WEIGHT|QTY|QUANTITY|CONTENTS?|VOL)|N\.?W\.?)\b", matched_segment, re.IGNORECASE):
                continue

        norm_val, can_unit, disp = normalize_quantity_value(num_str, unit_str)
        raw_match = m.group(0).strip()
        candidates.append((raw_match, norm_val, can_unit, disp, 0.95))

    if not candidates:
        # Check for standalone quantity only if explicit declaration label wasn't found,
        # but apply strict exclusion of any nutrition / serving size rows.
        standalone_re = re.compile(
            r"\b([0-9]+(?:\.[0-9]+)?)\s*([A-Za-z]+)\b",
            re.IGNORECASE,
        )
        for sm in standalone_re.finditer(text):
            num_str = sm.group(1).strip()
            unit_str = sm.group(2).strip().lower()
            if unit_str not in UNIT_NORMALIZATION:
                continue

            start = max(0, sm.start() - 40)
            end = min(len(text), sm.end() + 40)
            surrounding = text[start:end]
            if nutrition_noise_re.search(surrounding):
                continue
            if re.search(r"(?:₹|RS\.?|INR|PRICE|MRP)\s*[:\-.]?\s*0?\.[0-9]+", surrounding, re.IGNORECASE):
                continue

            norm_val, can_unit, disp = normalize_quantity_value(num_str, unit_str)
            candidates.append((sm.group(0).strip(), norm_val, can_unit, disp, 0.40))
            break

    if not candidates:
        return None, None, None, None, 0.0, "MISSING"

    high_conf = [c for c in candidates if c[4] >= 0.9]
    if high_conf:
        distinct_vals = {c[3] for c in high_conf}
        if len(distinct_vals) == 1:
            best = high_conf[0]
            return best[0], best[1], best[2], best[3], best[4], "FOUND"
        else:
            return "Conflicting quantity declarations", None, None, None, 0.40, "UNCLEAR"

    low = candidates[0]
    return low[0], low[1], low[2], low[3], low[4], "UNCLEAR"


def _extract_manufacturer(text: str) -> tuple[str | None, float]:
    """Extract manufacturer or packer entity name, prioritizing corporate indicators."""
    matches = list(re.finditer(PATTERNS["MANUFACTURER"], text, re.IGNORECASE))

    candidates = []
    entity_re = re.compile(
        r"\b(LTD|LIMITED|PVT|LLP|INC|INDUSTRIES|FOODS|LABS|MILLING|WORKS|ENTERPRISES|BEVERAGES|PRODUCTS|SNACKS|WAFERS|SPICES|DAIRY|AGRO|BAKERY|CONFECTIONERY|CORP|CORPORATION|CO|COMPANY)\b",
        re.IGNORECASE,
    )
    noise_re = re.compile(r"\b(have|minimum|saturated|compared|fat|sugar|oil|than|lic|fssai)\b", re.IGNORECASE)

    for m in matches:
        raw = m.group(1).strip()
        # Clean trailing noise or addresses after comma/newline
        clean = raw.split("\n")[0].strip()

        has_entity = bool(entity_re.search(clean))
        has_noise = bool(noise_re.search(clean))

        # If the match contains a corporate entity but also nutritional noise before it,
        # extract the corporate name immediately preceding the corporate suffix
        if has_entity:
            comp_match = re.search(
                r"([A-Z][A-Za-z0-9&.\s]{1,45}\b(?:LTD|LIMITED|PVT|LLP|INC|INDUSTRIES|FOODS|LABS|MILLING|WORKS|ENTERPRISES|BEVERAGES|PRODUCTS|SNACKS|WAFERS|SPICES|DAIRY|AGRO|BAKERY|CONFECTIONERY|CORP|CORPORATION|CO|COMPANY)\b(?:\s+(?:LTD|LIMITED|PVT|LLP|INC))?)",
                clean,
                re.IGNORECASE,
            )
            if comp_match:
                clean = comp_match.group(1).strip(" ,.")
            score = 0.95
        elif not has_noise:
            score = 0.70
        else:
            score = 0.30

        candidates.append((clean, score, has_entity, not has_noise))

    # Fallback: if no valid manufacturer candidate found from prefix patterns, check text for standalone company declaration
    if not candidates or all(c[1] < 0.5 for c in candidates):
        comp_direct = re.search(
            r"\b([A-Z][A-Za-z0-9&.\s]{1,45}\b(?:PVT\.?\s*LTD|PRIVATE\s*LIMITED|LIMITED|LTD|LLP|INC|CORP|CORPORATION|INDUSTRIES|FOODS|LABS|ENTERPRISES|PRODUCTS|BEVERAGES|SNACKS|WAFERS))\b",
            text,
            re.IGNORECASE,
        )
        if comp_direct:
            return comp_direct.group(1).strip(" ,."), 0.90

    if not candidates:
        return None, 0.0

    # Prioritize: has corporate entity marker, no comparative nutritional noise
    candidates.sort(key=lambda c: (c[2], c[3], c[1]), reverse=True)
    best = candidates[0]
    return best[0], best[1]


def extract_declarations(text: str) -> dict:
    result = {}
    for field in REQUIRED_FIELDS_BY_CATEGORY["PACKAGED_FOOD"]:
        raw_val = None
        norm_val = None
        unit = None
        val_disp = None
        confidence = 0.0
        state = "MISSING"

        if field == "MANUFACTURER":
            mfg_name, conf = _extract_manufacturer(text)
            if mfg_name:
                raw_val = mfg_name
                norm_val = mfg_name
                val_disp = mfg_name
                confidence = conf
                state = "FOUND"
        elif field == "NET_QUANTITY":
            q_raw, q_norm, q_unit, q_disp, q_conf, q_state = _extract_net_quantity(text)
            if q_state == "FOUND" and q_disp:
                raw_val = q_raw
                norm_val = q_norm
                unit = q_unit
                val_disp = q_disp
                confidence = q_conf
                state = "FOUND"
            elif q_state == "UNCLEAR":
                raw_val = q_raw
                confidence = q_conf
                state = "UNCLEAR"
        else:
            pattern = PATTERNS.get(field)
            if pattern:
                match = re.search(pattern, text, re.IGNORECASE)
                if match:
                    raw_val = match.group(1).strip()
                    norm_val = raw_val
                    val_disp = raw_val
                    confidence = 0.95
                    state = "FOUND"

                    if field == "MRP":
                        try:
                            norm_val = float(raw_val)
                        except ValueError:
                            norm_val = raw_val
                        unit = "INR"

        # Fallback for COUNTRY_OF_ORIGIN if keyword prefix is omitted but domestic origin is stated
        if field == "COUNTRY_OF_ORIGIN" and not raw_val:
            india_match = re.search(r"\b(INDIA)\b", text, re.IGNORECASE)
            if india_match:
                raw_val = "India"
                norm_val = "India"
                val_disp = "India"
                confidence = 0.90
                state = "FOUND"

        if raw_val is not None and state == "FOUND":
            decl_item = DeclarationItem(
                raw_text=raw_val,
                value=str(val_disp if val_disp is not None else raw_val),
                normalized_value=norm_val,
                unit=unit,
                confidence=confidence,
                state="FOUND",
            )
        elif state == "UNCLEAR":
            decl_item = DeclarationItem(
                raw_text=raw_val,
                value=None,
                normalized_value=None,
                unit=None,
                confidence=0.40,
                state="UNCLEAR",
            )
        else:
            decl_item = DeclarationItem(
                raw_text=None,
                value=None,
                normalized_value=None,
                unit=None,
                confidence=0.0,
                state="MISSING",
            )

        result[field] = decl_item
        result[field.lower()] = decl_item

    return result


def required_fields_for_category(category: str) -> list:
    if not category:
        return []
    return REQUIRED_FIELDS_BY_CATEGORY.get(category.upper(), [])


def extract_declarations_structured(
    tokens: list[dict],
    fallback_text: str | None = None,
    category: str = "PACKAGED_FOOD",
) -> dict:
    """Extract declarations using geometric label-value association with text fallback.

    Parameters
    ----------
    tokens : list[dict]
        Structured OCR tokens containing text, x, y, w, h, and confidence.
    fallback_text : Optional[str]
        Raw flattened text from OCR to fall back to when tokens are absent or unassociated.
    category : str
        Commodity category (default 'PACKAGED_FOOD').

    Returns
    -------
    dict[str, DeclarationItem]
        Map of declaration items indexed by both uppercase and lowercase field names.
    """
    req_fields = required_fields_for_category(category)
    if not req_fields:
        req_fields = REQUIRED_FIELDS_BY_CATEGORY["PACKAGED_FOOD"]

    # If no tokens are provided, fall back to flat text extraction
    if not tokens:
        if fallback_text:
            return extract_declarations(fallback_text)
        empty_res = {}
        for f in req_fields:
            item = DeclarationItem(raw_text=None, value=None, normalized_value=None, unit=None, confidence=0.0, state="MISSING")
            empty_res[f] = item
            empty_res[f.lower()] = item
        return empty_res

    # Run geometric label association
    try:
        associated = associate_labels(tokens, target_fields=req_fields)
    except Exception:
        if fallback_text:
            return extract_declarations(fallback_text)
        associated = {}

    # Also compute flat text fallback declarations if text is available
    fallback_decls = extract_declarations(fallback_text) if fallback_text else {}

    result = {}
    for field in req_fields:
        assoc = associated.get(field)
        decl_item = None

        if assoc and assoc.state == "FOUND" and assoc.raw_text:
            raw_val = assoc.raw_text.strip()
            norm_val = raw_val
            unit = None
            conf = 0.95
            bb = assoc.bounding_box

            val_disp = raw_val
            if field == "NET_QUANTITY":
                num_match = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*([A-Za-z]+)", raw_val)
                if num_match:
                    num_str = num_match.group(1)
                    unit_str = num_match.group(2)
                    norm_num, can_unit, disp = normalize_quantity_value(num_str, unit_str)
                    norm_val = norm_num
                    unit = can_unit
                    val_disp = disp
                else:
                    q_raw, q_norm, q_unit, q_disp, q_conf, q_state = _extract_net_quantity(raw_val)
                    if q_disp:
                        norm_val = q_norm
                        unit = q_unit
                        val_disp = q_disp
                    else:
                        val_disp = raw_val
            elif field == "MRP":
                num_match = re.search(r"([0-9]+(?:\.[0-9]{1,2})?)", raw_val)
                if num_match:
                    try:
                        norm_val = float(num_match.group(1))
                    except ValueError:
                        norm_val = raw_val
                else:
                    norm_val = raw_val
                unit = "INR"
            elif field == "MANUFACTURER":
                mfg_name, mfg_conf = _extract_manufacturer(raw_val)
                if not mfg_name and fallback_text:
                    mfg_name, mfg_conf = _extract_manufacturer(fallback_text)
                if mfg_name:
                    norm_val = mfg_name
                    val_disp = mfg_name
                    conf = mfg_conf
                else:
                    clean_name = re.sub(r"^(?:MANUFACTURER|MFD|MFG|PACKED|MARKETED|BY)[:\s\-]+", "", raw_val, flags=re.IGNORECASE).strip()
                    norm_val = clean_name or raw_val
                    val_disp = norm_val
                    conf = 0.85
            elif field == "COUNTRY_OF_ORIGIN":
                norm_val = raw_val.title()
                val_disp = norm_val

            decl_item = DeclarationItem(
                raw_text=raw_val,
                value=str(val_disp if val_disp is not None else raw_val),
                normalized_value=norm_val,
                unit=unit,
                confidence=conf,
                state="FOUND",
                bounding_box=bb,
            )
        elif assoc and assoc.state == "UNCLEAR":
            # If geometric association was unclear but text fallback found a confident declaration, use fallback
            fb_item = fallback_decls.get(field)
            if fb_item and fb_item.state == "FOUND" and fb_item.value:
                decl_item = fb_item
            else:
                decl_item = DeclarationItem(
                    raw_text=assoc.raw_text,
                    value=None,
                    normalized_value=None,
                    unit=None,
                    confidence=0.40,
                    state="UNCLEAR",
                    bounding_box=assoc.bounding_box,
                )
        else:
            # Association is MISSING — check if fallback text found a confident match
            fb_item = fallback_decls.get(field)
            if fb_item and fb_item.state == "FOUND" and fb_item.value:
                decl_item = fb_item
            else:
                decl_item = DeclarationItem(
                    raw_text=None,
                    value=None,
                    normalized_value=None,
                    unit=None,
                    confidence=0.0,
                    state="MISSING",
                )

        result[field] = decl_item
        result[field.lower()] = decl_item

    return result