"""FoodSure 360 — Expiry-Date Assessment Service.

Extracts, classifies, and evaluates package date declarations:
- MFG / MFD / Manufacturing Date / PKD / Packed Date
- EXP / Expiry / Expiration Date
- USE BY / USE BY DATE
- BEST BEFORE / BEST BEFORE DATE
- BEST BEFORE X MONTHS/DAYS/WEEKS FROM MANUFACTURE OR PACKAGING

Evaluation States:
- EXPIRED: Expiry / Use-by / Best-before date has elapsed relative to reference date.
- NOT_EXPIRED: Expiry / Use-by / Best-before date is in the future relative to reference date.
- INCONCLUSIVE: Ambiguous, missing, invalid date, or duration missing its starting date.

Conservative Month/Year-Only Interpretation Policy:
When a package declares an expiry / best-before date using only month and year (e.g. MM/YYYY):
1. The evaluation operates strictly at month resolution to avoid inventing an arbitrary calendar day.
2. If (current_year, current_month) > (exp_year, exp_month): The declared validity period has
   completely elapsed -> EXPIRED.
3. If (current_year, current_month) < (exp_year, exp_month): The declared validity month is in
   the future -> NOT_EXPIRED.
4. If (current_year, current_month) == (exp_year, exp_month): The reference date is within the
   declared validity month -> NOT_EXPIRED (reaches month-end soon; exact day not declared).

Safety & Uncertainty Principles:
- An unexpired date confirms regulatory date validity only; it NEVER guarantees food safety,
  proper storage conditions, or absence of contamination.
- A passed Best-Before date indicates that optimal sensory/nutritional quality has lapsed;
  it is NEVER equated with proof that the commodity is toxic or unsafe.
- Unreadable or ambiguous dates are NEVER guessed; they are flagged as INCONCLUSIVE.
"""
from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timezone
from typing import Optional, Tuple, Union

try:
    from backend.models.schemas import DateType, ExpiryAssessmentResult, ExpiryState
except ImportError:
    from models.schemas import DateType, ExpiryAssessmentResult, ExpiryState

MONTH_NAMES = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

MONTH_REGEX_PART = r"(?:JAN(?:UARY)?|FEB(?:RUARY)?|MAR(?:CH)?|APR(?:IL)?|MAY|JUN(?:E)?|JUL(?:Y)?|AUG(?:UST)?|SEP(?:T(?:EMBER)?)?|OCT(?:OBER)?|NOV(?:EMBER)?|DEC(?:EMBER)?)"

# Disqualification / Noise patterns: items that MUST NEVER be interpreted as dates
DISQUALIFY_PREFIX_PATTERNS = [
    r"\b(?:BATCH|LOT|B\.?\s*NO|LOT\s*NO)\b",
    r"\b(?:MRP|M\.?R\.?P\.?|RS\.?|INR|₹)\b",
    r"\b(?:FSSAI|LIC(?:\s*NO)?|LICENSE)\b",
    r"\b(?:ENERGY|KCAL|CALORIES|PROTEIN|CARBOHYDRATE|FAT|SODIUM)\b",
    r"\b(?:NET\s*(?:QTY|WT|WEIGHT|CONTENTS?))\b",
]


def add_months(orig_date: date, months: int) -> date:
    """Add calendar months to a date, pinning to month-end on day overflow."""
    new_year = orig_date.year + (orig_date.month + months - 1) // 12
    new_month = (orig_date.month + months - 1) % 12 + 1
    max_day = calendar.monthrange(new_year, new_month)[1]
    new_day = min(orig_date.day, max_day)
    return date(new_year, new_month, new_day)


WORD_NUMBERS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "eighteen": 18, "twenty four": 24,
    "twenty-four": 24, "twentyfour": 24,
}


def add_months_to_year_month(year: int, month: int, months: int) -> Tuple[int, int]:
    """Add calendar months to a year-month tuple."""
    new_year = year + (month + months - 1) // 12
    new_month = (month + months - 1) % 12 + 1
    return new_year, new_month


def normalize_year(yy_or_yyyy: int) -> int:
    """Normalize 2-digit or 4-digit year into full 4-digit Gregorian year."""
    if yy_or_yyyy < 100:
        # Packaged foods belong to 2000s era
        return 2000 + yy_or_yyyy
    return yy_or_yyyy


def parse_date_tokens(d_str: str, m_str: str, y_str: str) -> Optional[date]:
    """Parse numeric/textual day, month, and year tokens into a valid calendar date."""
    try:
        y = normalize_year(int(y_str))
        if not (1990 <= y <= 2099):
            return None

        if m_str.lower() in MONTH_NAMES:
            m = MONTH_NAMES[m_str.lower()]
        else:
            m = int(m_str)

        if not (1 <= m <= 12):
            return None

        # Strip ordinals like '15th', '1st', '2nd'
        clean_d = re.sub(r"[^\d]", "", d_str)
        if not clean_d:
            return None
        d = int(clean_d)
        max_d = calendar.monthrange(y, m)[1]
        if not (1 <= d <= max_d):
            return None

        return date(y, m, d)
    except (ValueError, TypeError):
        return None


def parse_month_year_tokens(m_str: str, y_str: str) -> Optional[Tuple[int, int]]:
    """Parse month and year tokens into (year, month)."""
    try:
        y = normalize_year(int(y_str))
        if not (1990 <= y <= 2099):
            return None

        if m_str.lower() in MONTH_NAMES:
            m = MONTH_NAMES[m_str.lower()]
        else:
            m = int(m_str)

        if not (1 <= m <= 12):
            return None

        return y, m
    except (ValueError, TypeError):
        return None


def extract_best_before_duration(text: str) -> Optional[Tuple[int, str, str]]:
    """Extract Best Before duration statement (e.g. '6 months', '180 days', 'six months').
    
    Supports:
    - Numeric ('6 months', '180 days', '2 years')
    - Word numbers ('six months', 'twelve months')
    - Extensions: 'FROM MANUFACTURE OR PACKAGING', 'FROM DATE OF PKG', etc.
    
    Returns: (duration_value, unit, matched_text) or None
    """
    word_num_pattern = "|".join(re.escape(k) for k in WORD_NUMBERS.keys())
    pattern = re.compile(
        r"\b(?:BEST\s*BEFORE|USE\s*(?:WITHIN|BY))\s*[:\-]?\s*"
        rf"(\d{{1,3}}|{word_num_pattern})\s*"
        r"(MONTHS?|DAYS?|WEEKS?|YEARS?)"
        r"(?:\s*(?:FROM|OF)?\s*(?:DATE\s*OF)?\s*(?:MFG|MANUFACTURE|MANUFACTURING|PKD|PACKAGING|PACKED|BOTTLED|PKG|PACKING|\s*OR\s*)+)?",
        re.IGNORECASE,
    )
    m = pattern.search(text)
    if m:
        try:
            val_raw = m.group(1).lower().strip()
            if val_raw in WORD_NUMBERS:
                val = WORD_NUMBERS[val_raw]
            else:
                val = int(val_raw)
            unit = m.group(2).lower()
            return val, unit, m.group(0).strip()
        except (ValueError, IndexError):
            return None
    return None


def extract_raw_date_declarations(text: str) -> list[dict]:
    """Scan OCR text for date declarations with classifying labels.
    
    Returns list of dicts:
    {
        "date_type": DateType,
        "raw_text": str,
        "date_obj": Optional[date],
        "year_month": Optional[Tuple[int, int]],
        "confidence": float
    }
    """
    declarations = []

    # 1. Full date (DD/MM/YYYY, DD-MM-YYYY, DD.MM.YYYY, DD-MMM-YYYY, DD MMM YYYY)
    full_date_dmy_regex = re.compile(
        r"(?P<prefix>\b(?:EXP(?:IRY)?(?:\s*DATE)?|EXPIRATION(?:\s*DATE)?|USE\s*BY(?:\s*DATE)?|USE\s*BEFORE|BEST\s*BEFORE(?:\s*DATE)?|B\.?B\.?|MFG(?:\s*DATE)?|MFD(?:\s*DATE)?|MANUFACTUR(?:ED|ING)?(?:\s*DATE)?|PKD(?:\s*DATE)?|PACKED(?:\s*ON)?|DATE\s*OF\s*(?:MFG|PKD|PACKING))\b)?"
        r"\s*[:\-\.]?\s*"
        r"(?P<day>\b[0-3]?[0-9](?:st|nd|rd|th)?)"
        r"(?:[\/\-\.\s]+)"
        r"(?P<month>[0-1]?[0-9]|" + MONTH_REGEX_PART + r")"
        r"(?:[\/\-\.\s]+)"
        r"(?P<year>[0-9]{2,4})\b",
        re.IGNORECASE,
    )

    # 2. Full date ISO format (YYYY-MM-DD, YYYY/MM/DD, YYYY.MM.DD)
    full_date_ymd_regex = re.compile(
        r"(?P<prefix>\b(?:EXP(?:IRY)?(?:\s*DATE)?|EXPIRATION(?:\s*DATE)?|USE\s*BY(?:\s*DATE)?|USE\s*BEFORE|BEST\s*BEFORE(?:\s*DATE)?|B\.?B\.?|MFG(?:\s*DATE)?|MFD(?:\s*DATE)?|MANUFACTUR(?:ED|ING)?(?:\s*DATE)?|PKD(?:\s*DATE)?|PACKED(?:\s*ON)?|DATE\s*OF\s*(?:MFG|PKD|PACKING))\b)?"
        r"\s*[:\-\.]?\s*"
        r"(?P<year>[12][0-9]{3})"
        r"[\/\-\.]"
        r"(?P<month>[0-1]?[0-9])"
        r"[\/\-\.]"
        r"(?P<day>[0-3]?[0-9])\b",
        re.IGNORECASE,
    )

    # 3. Full date textual month first (MMM DD, YYYY or MMM DD YYYY)
    full_date_mdy_regex = re.compile(
        r"(?P<prefix>\b(?:EXP(?:IRY)?(?:\s*DATE)?|EXPIRATION(?:\s*DATE)?|USE\s*BY(?:\s*DATE)?|USE\s*BEFORE|BEST\s*BEFORE(?:\s*DATE)?|B\.?B\.?|MFG(?:\s*DATE)?|MFD(?:\s*DATE)?|MANUFACTUR(?:ED|ING)?(?:\s*DATE)?|PKD(?:\s*DATE)?|PACKED(?:\s*ON)?|DATE\s*OF\s*(?:MFG|PKD|PACKING))\b)?"
        r"\s*[:\-\.]?\s*"
        r"(?P<month>" + MONTH_REGEX_PART + r")"
        r"[\/\-\.\s]+"
        r"(?P<day>[0-3]?[0-9](?:st|nd|rd|th)?)"
        r"[\/\-\.\s,]+"
        r"(?P<year>[0-9]{2,4})\b",
        re.IGNORECASE,
    )

    # 4. Month/Year only with prefix keyword (e.g. "EXP: 05/2026", "BEST BEFORE: OCT 2026", "PKD 12/25")
    month_year_regex = re.compile(
        r"(?P<prefix>\b(?:EXP(?:IRY)?(?:\s*DATE)?|EXPIRATION(?:\s*DATE)?|USE\s*BY(?:\s*DATE)?|USE\s*BEFORE|BEST\s*BEFORE(?:\s*DATE)?|B\.?B\.?|MFG(?:\s*DATE)?|MFD(?:\s*DATE)?|MANUFACTUR(?:ED|ING)?(?:\s*DATE)?|PKD(?:\s*DATE)?|PACKED(?:\s*ON)?|DATE\s*OF\s*(?:MFG|PKD|PACKING))\b)"
        r"\s*[:\-\.]?\s*"
        r"(?P<month>[0-1]?[0-9]|" + MONTH_REGEX_PART + r")"
        r"(?:[\/\-\.\s]+)"
        r"(?P<year>[0-9]{2,4})\b(?![\/\-\.][0-9])",
        re.IGNORECASE,
    )

    # Helper: Check if matched position is disqualified (e.g. batch number, price, nutrition)
    def is_disqualified(start_idx: int, prefix: Optional[str]) -> bool:
        if prefix:
            # If an explicit date keyword is present, it is valid unless directly qualified as a batch number
            preceding = text[max(0, start_idx - 15):start_idx]
            if re.search(r"\b(?:BATCH|LOT|B\.?\s*NO|LOT\s*NO)\b", preceding, re.IGNORECASE):
                return True
            return False
        # If no explicit date prefix (isolated number), check if preceded by ANY disqualifier
        window = text[max(0, start_idx - 35):start_idx]
        for dq in DISQUALIFY_PREFIX_PATTERNS:
            if re.search(dq, window, re.IGNORECASE):
                return True
        return False

    def classify_prefix(prefix_text: Optional[str]) -> str:
        if not prefix_text:
            return DateType.UNKNOWN.value
        p = prefix_text.upper()
        if re.search(r"\b(?:EXP|EXPIRY|EXPIRATION)\b", p):
            return DateType.EXPIRY_DATE.value
        if re.search(r"\bUSE\s*(?:BY|BEFORE)\b", p):
            return DateType.USE_BY_DATE.value
        if re.search(r"\b(?:BEST\s*BEFORE|B\.?B\.?)\b", p):
            return DateType.BEST_BEFORE_DATE.value
        if re.search(r"\b(?:MFG|MFD|MANUFACTUR|PKD|PACKED|PACKING)\b", p):
            return DateType.MFG_DATE.value
        return DateType.UNKNOWN.value

    # Scan for Full DMY Dates
    for m in full_date_dmy_regex.finditer(text):
        prefix = m.group("prefix")
        if is_disqualified(m.start(), prefix):
            continue
        d_val = parse_date_tokens(m.group("day"), m.group("month"), m.group("year"))
        if d_val:
            date_type = classify_prefix(prefix)
            declarations.append({
                "date_type": date_type,
                "raw_text": m.group(0).strip(),
                "date_obj": d_val,
                "year_month": None,
                "confidence": 1.0 if prefix else 0.50,
                "has_prefix": bool(prefix),
            })

    # Scan for Full YMD (ISO) Dates
    for m in full_date_ymd_regex.finditer(text):
        matched_str = m.group(0).strip()
        if any(matched_str in d["raw_text"] for d in declarations if d["date_obj"]):
            continue
        prefix = m.group("prefix")
        if is_disqualified(m.start(), prefix):
            continue
        d_val = parse_date_tokens(m.group("day"), m.group("month"), m.group("year"))
        if d_val:
            date_type = classify_prefix(prefix)
            declarations.append({
                "date_type": date_type,
                "raw_text": matched_str,
                "date_obj": d_val,
                "year_month": None,
                "confidence": 1.0 if prefix else 0.50,
                "has_prefix": bool(prefix),
            })

    # Scan for Full MDY (e.g. OCT 15, 2026) Dates
    for m in full_date_mdy_regex.finditer(text):
        matched_str = m.group(0).strip()
        if any(matched_str in d["raw_text"] for d in declarations if d["date_obj"]):
            continue
        prefix = m.group("prefix")
        if is_disqualified(m.start(), prefix):
            continue
        d_val = parse_date_tokens(m.group("day"), m.group("month"), m.group("year"))
        if d_val:
            date_type = classify_prefix(prefix)
            declarations.append({
                "date_type": date_type,
                "raw_text": matched_str,
                "date_obj": d_val,
                "year_month": None,
                "confidence": 1.0 if prefix else 0.50,
                "has_prefix": bool(prefix),
            })

    # Scan for Month/Year dates (must have prefix keyword to prevent false positives)
    for m in month_year_regex.finditer(text):
        prefix = m.group("prefix")
        if is_disqualified(m.start(), prefix):
            continue
        # Avoid re-matching parts of an already-captured full date
        matched_str = m.group(0).strip()
        if any(matched_str in d["raw_text"] for d in declarations if d["date_obj"]):
            continue

        ym_val = parse_month_year_tokens(m.group("month"), m.group("year"))
        if ym_val:
            date_type = classify_prefix(prefix)
            declarations.append({
                "date_type": date_type,
                "raw_text": matched_str,
                "date_obj": None,
                "year_month": ym_val,
                "confidence": 1.0,
                "has_prefix": True,
            })

    return declarations


def assess_expiry(
    text: str,
    reference_date: Optional[date] = None,
    session_declarations: Optional[dict] = None,
    ocr_confidence: Optional[float] = None,
) -> ExpiryAssessmentResult:
    """Perform deterministic expiry date assessment on OCR text.
    
    Args:
        text: OCR text extracted from package photo(s).
        reference_date: Calendar date to evaluate against (defaults to today UTC).
        session_declarations: Optional dictionary of extracted declarations from other views.
        ocr_confidence: Optional normalized OCR detection confidence (0.0 to 1.0).
        
    Returns:
        ExpiryAssessmentResult with state (EXPIRED / NOT_EXPIRED / INCONCLUSIVE),
        classified date_type, extracted raw text, parsed ISO date, and explanation.
    """
    ref_date = reference_date if reference_date is not None else datetime.now(timezone.utc).date()
    ref_date_str = ref_date.isoformat()

    def get_confidence(base_weight: float) -> float:
        if ocr_confidence is not None:
            return round(min(1.0, max(0.0, float(ocr_confidence))) * base_weight, 2)
        return round(base_weight, 2)

    if not text or not text.strip():
        return ExpiryAssessmentResult(
            state=ExpiryState.INCONCLUSIVE.value,
            date_type=None,
            extracted_text=None,
            parsed_date=None,
            explanation="No text available for expiry date assessment.",
            confidence=0.0,
            reference_date=ref_date_str,
        )

    # 1. Check for Best Before duration statements
    duration_info = extract_best_before_duration(text)

    # 2. Extract classified date declarations
    raw_dates = extract_raw_date_declarations(text)

    # 3. Categorize extracted dates
    expiry_dates = [d for d in raw_dates if d["date_type"] in (
        DateType.EXPIRY_DATE.value,
        DateType.USE_BY_DATE.value,
        DateType.BEST_BEFORE_DATE.value,
    )]
    mfg_dates = [d for d in raw_dates if d["date_type"] == DateType.MFG_DATE.value]
    ambiguous_dates = [d for d in raw_dates if d["date_type"] == DateType.UNKNOWN.value]

    # Also check if session_declarations has a previously identified MFG_DATE (flat or nested)
    if not mfg_dates and session_declarations:
        candidate_items = []
        if isinstance(session_declarations, dict):
            # Direct field lookup
            for k in ("MFG_DATE", "mfg_date", "pkd_date", "PKD_DATE"):
                if k in session_declarations:
                    candidate_items.append(session_declarations[k])
            # Nested per-image lookup
            for val in session_declarations.values():
                if isinstance(val, dict):
                    for k in ("MFG_DATE", "mfg_date", "pkd_date", "PKD_DATE"):
                        if k in val:
                            candidate_items.append(val[k])
        for decl in candidate_items:
            val_text = None
            if hasattr(decl, "value") and getattr(decl, "state", "FOUND") == "FOUND":
                val_text = getattr(decl, "value", None)
            elif isinstance(decl, dict) and decl.get("state") == "FOUND":
                val_text = decl.get("value")
            elif isinstance(decl, str):
                val_text = decl
            if val_text:
                extra_mfg = extract_raw_date_declarations(f"MFG: {val_text}")
                if extra_mfg:
                    mfg_dates.extend(extra_mfg)
                    break

    # Also check if session_declarations has an identified EXPIRY_DATE / USE_BY (flat or nested from label association)
    if not expiry_dates and session_declarations:
        candidate_exp_items = []
        if isinstance(session_declarations, dict):
            for k in ("EXPIRY_DATE", "expiry_date", "BEST_BEFORE", "best_before", "USE_BY", "use_by", "EXP_DATE", "exp_date"):
                if k in session_declarations:
                    candidate_exp_items.append(session_declarations[k])
            for val in session_declarations.values():
                if isinstance(val, dict):
                    for k in ("EXPIRY_DATE", "expiry_date", "BEST_BEFORE", "best_before", "USE_BY", "use_by", "EXP_DATE", "exp_date"):
                        if k in val:
                            candidate_exp_items.append(val[k])
        for decl in candidate_exp_items:
            val_text = None
            if hasattr(decl, "value") and getattr(decl, "state", "FOUND") == "FOUND":
                val_text = getattr(decl, "value", None)
            elif isinstance(decl, dict) and decl.get("state") == "FOUND":
                val_text = decl.get("value")
            elif isinstance(decl, str):
                val_text = decl
            if val_text:
                extra_exp = extract_raw_date_declarations(f"EXPIRY: {val_text}")
                if extra_exp:
                    expiry_dates.extend(extra_exp)
                    break

    # Resolve MFG date string if present
    mfg_iso_str: Optional[str] = None
    mfg_date_obj: Optional[date] = None
    mfg_ym: Optional[Tuple[int, int]] = None
    if mfg_dates:
        primary_mfg = mfg_dates[0]
        if primary_mfg["date_obj"]:
            mfg_date_obj = primary_mfg["date_obj"]
            mfg_iso_str = mfg_date_obj.isoformat()
        elif primary_mfg["year_month"]:
            mfg_ym = primary_mfg["year_month"]
            mfg_iso_str = f"{mfg_ym[0]:04d}-{mfg_ym[1]:02d}"

    # =========================================================================
    # SCENARIO A: Direct Expiry / Use-by / Best-before Date Found
    # =========================================================================
    if expiry_dates:
        # Check for multiple conflicting expiry dates
        distinct_full_dates = {d["date_obj"] for d in expiry_dates if d["date_obj"]}
        distinct_ym_dates = {d["year_month"] for d in expiry_dates if d["year_month"]}

        if len(distinct_full_dates) > 1 or len(distinct_ym_dates) > 1:
            all_raw = "; ".join(d["raw_text"] for d in expiry_dates)
            return ExpiryAssessmentResult(
                state=ExpiryState.INCONCLUSIVE.value,
                date_type=expiry_dates[0]["date_type"],
                extracted_text=all_raw,
                parsed_date=None,
                mfg_date=mfg_iso_str,
                explanation="INCONCLUSIVE: Conflicting expiry date declarations detected on the package.",
                confidence=0.50,
                reference_date=ref_date_str,
            )

        target = expiry_dates[0]
        dtype = target["date_type"]
        type_label = dtype.replace("_", " ").title()

        # Sanity check: Expiry date must not precede Manufacturing date
        if target["date_obj"] and mfg_date_obj and target["date_obj"] < mfg_date_obj:
            return ExpiryAssessmentResult(
                state=ExpiryState.INCONCLUSIVE.value,
                date_type=dtype,
                extracted_text=target["raw_text"],
                parsed_date=target["date_obj"].isoformat(),
                mfg_date=mfg_iso_str,
                explanation=(
                    f"INCONCLUSIVE: Declared {type_label} ({target['date_obj'].strftime('%d/%m/%Y')}) "
                    f"precedes Manufacturing date ({mfg_date_obj.strftime('%d/%m/%Y')}). Likely OCR misread."
                ),
                confidence=0.40,
                reference_date=ref_date_str,
            )

        # Full calendar date comparison
        if target["date_obj"]:
            exp_date = target["date_obj"]
            exp_iso = exp_date.isoformat()
            exp_display = exp_date.strftime("%d/%m/%Y")

            if ref_date > exp_date:
                days_past = (ref_date - exp_date).days
                if dtype == DateType.BEST_BEFORE_DATE.value:
                    expl = (
                        f"Product is EXPIRED (past Best Before date {exp_display}, lapsed {days_past} days ago). "
                        "Note: A passed Best-Before date indicates optimal quality has lapsed; "
                        "it is not definitive proof that the commodity is unsafe."
                    )
                else:
                    expl = (
                        f"Product is EXPIRED. Declared {type_label} was {exp_display} ({days_past} days ago). "
                        "Note: Regulatory date validity has lapsed."
                    )
                return ExpiryAssessmentResult(
                    state=ExpiryState.EXPIRED.value,
                    date_type=dtype,
                    extracted_text=target["raw_text"],
                    parsed_date=exp_iso,
                    mfg_date=mfg_iso_str,
                    explanation=expl,
                    confidence=get_confidence(target["confidence"]),
                    reference_date=ref_date_str,
                )
            else:
                days_left = (exp_date - ref_date).days
                expl = (
                    f"Product is NOT EXPIRED. Declared {type_label} is {exp_display} ({days_left} days remaining). "
                    "Note: Unexpired status indicates regulatory date validity; "
                    "it does not guarantee food safety, quality, or proper storage conditions."
                )
                return ExpiryAssessmentResult(
                    state=ExpiryState.NOT_EXPIRED.value,
                    date_type=dtype,
                    extracted_text=target["raw_text"],
                    parsed_date=exp_iso,
                    mfg_date=mfg_iso_str,
                    explanation=expl,
                    confidence=get_confidence(target["confidence"]),
                    reference_date=ref_date_str,
                )

        # Month/Year only comparison (Conservative interpretation without day invention)
        elif target["year_month"]:
            ey, em = target["year_month"]
            ym_iso = f"{ey:04d}-{em:02d}"
            ym_display = f"{em:02d}/{ey:04d}"

            if (ref_date.year, ref_date.month) > (ey, em):
                expl = (
                    f"Product is EXPIRED. Declared {type_label} month was {ym_display}. "
                    "Under conservative month-resolution assessment, the declared validity month has completely elapsed."
                )
                return ExpiryAssessmentResult(
                    state=ExpiryState.EXPIRED.value,
                    date_type=dtype,
                    extracted_text=target["raw_text"],
                    parsed_date=ym_iso,
                    mfg_date=mfg_iso_str,
                    explanation=expl,
                    confidence=get_confidence(target["confidence"]),
                    reference_date=ref_date_str,
                )
            elif (ref_date.year, ref_date.month) < (ey, em):
                expl = (
                    f"Product is NOT EXPIRED. Declared {type_label} month is {ym_display} (future month). "
                    "Note: Unexpired status indicates regulatory date validity; it does not guarantee food safety."
                )
                return ExpiryAssessmentResult(
                    state=ExpiryState.NOT_EXPIRED.value,
                    date_type=dtype,
                    extracted_text=target["raw_text"],
                    parsed_date=ym_iso,
                    mfg_date=mfg_iso_str,
                    explanation=expl,
                    confidence=get_confidence(target["confidence"]),
                    reference_date=ref_date_str,
                )
            else:
                # Within expiry month
                expl = (
                    f"Product is NOT EXPIRED (currently in declared {type_label} month {ym_display}). "
                    "Note: The declaration specifies month/year without an explicit day; "
                    "product reaches the end of its declared month soon."
                )
                return ExpiryAssessmentResult(
                    state=ExpiryState.NOT_EXPIRED.value,
                    date_type=dtype,
                    extracted_text=target["raw_text"],
                    parsed_date=ym_iso,
                    mfg_date=mfg_iso_str,
                    explanation=expl,
                    confidence=get_confidence(target["confidence"]),
                    reference_date=ref_date_str,
                )

    # =========================================================================
    # SCENARIO B: Best-Before Duration Statement Detected (e.g. 6 Months from Mfg)
    # =========================================================================
    if duration_info:
        dur_val, dur_unit, dur_raw = duration_info

        if not mfg_dates:
            return ExpiryAssessmentResult(
                state=ExpiryState.INCONCLUSIVE.value,
                date_type=DateType.BEST_BEFORE_DURATION.value,
                extracted_text=dur_raw,
                parsed_date=None,
                mfg_date=None,
                best_before_duration=f"{dur_val} {dur_unit}",
                explanation=(
                    f"INCONCLUSIVE: Best-Before duration statement detected ('{dur_raw}'), "
                    "but manufacturing or packaging date was not found or is unverified."
                ),
                confidence=get_confidence(0.60),
                reference_date=ref_date_str,
            )

        # Calculate expiration date from Mfg Date
        if mfg_date_obj:
            if "month" in dur_unit:
                calc_date = add_months(mfg_date_obj, dur_val)
            elif "year" in dur_unit:
                calc_date = add_months(mfg_date_obj, dur_val * 12)
            elif "day" in dur_unit:
                from datetime import timedelta
                calc_date = mfg_date_obj + timedelta(days=dur_val)
            elif "week" in dur_unit:
                from datetime import timedelta
                calc_date = mfg_date_obj + timedelta(weeks=dur_val)
            else:
                calc_date = None

            if calc_date:
                calc_iso = calc_date.isoformat()
                calc_display = calc_date.strftime("%d/%m/%Y")
                mfg_display = mfg_date_obj.strftime("%d/%m/%Y")

                if ref_date > calc_date:
                    days_past = (ref_date - calc_date).days
                    expl = (
                        f"Product is EXPIRED. Calculated Best Before date was {calc_display} "
                        f"({dur_val} {dur_unit} from Mfg {mfg_display}, lapsed {days_past} days ago). "
                        "Note: A passed Best-Before date indicates optimal quality has lapsed; "
                        "it is not definitive proof that the commodity is unsafe."
                    )
                    return ExpiryAssessmentResult(
                        state=ExpiryState.EXPIRED.value,
                        date_type=DateType.BEST_BEFORE_DURATION.value,
                        extracted_text=dur_raw,
                        parsed_date=calc_iso,
                        mfg_date=mfg_iso_str,
                        best_before_duration=f"{dur_val} {dur_unit}",
                        explanation=expl,
                        confidence=get_confidence(0.90),
                        reference_date=ref_date_str,
                    )
                else:
                    days_left = (calc_date - ref_date).days
                    expl = (
                        f"Product is NOT EXPIRED. Calculated Best Before date is {calc_display} "
                        f"({dur_val} {dur_unit} from Mfg {mfg_display}, {days_left} days remaining). "
                        "Note: Date validity indicates compliance; it does not guarantee food safety."
                    )
                    return ExpiryAssessmentResult(
                        state=ExpiryState.NOT_EXPIRED.value,
                        date_type=DateType.BEST_BEFORE_DURATION.value,
                        extracted_text=dur_raw,
                        parsed_date=calc_iso,
                        mfg_date=mfg_iso_str,
                        best_before_duration=f"{dur_val} {dur_unit}",
                        explanation=expl,
                        confidence=get_confidence(0.90),
                        reference_date=ref_date_str,
                    )

        elif mfg_ym:
            if "month" in dur_unit or "year" in dur_unit:
                add_m = dur_val if "month" in dur_unit else dur_val * 12
                calc_y, calc_m = add_months_to_year_month(mfg_ym[0], mfg_ym[1], add_m)
                calc_ym_iso = f"{calc_y:04d}-{calc_m:02d}"
                calc_ym_display = f"{calc_m:02d}/{calc_y:04d}"

                if (ref_date.year, ref_date.month) > (calc_y, calc_m):
                    expl = (
                        f"Product is EXPIRED. Calculated Best Before month was {calc_ym_display} "
                        f"({dur_val} {dur_unit} from Mfg {mfg_ym[1]:02d}/{mfg_ym[0]:04d})."
                    )
                    return ExpiryAssessmentResult(
                        state=ExpiryState.EXPIRED.value,
                        date_type=DateType.BEST_BEFORE_DURATION.value,
                        extracted_text=dur_raw,
                        parsed_date=calc_ym_iso,
                        mfg_date=mfg_iso_str,
                        best_before_duration=f"{dur_val} {dur_unit}",
                        explanation=expl,
                        confidence=get_confidence(0.85),
                        reference_date=ref_date_str,
                    )
                else:
                    expl = (
                        f"Product is NOT EXPIRED. Calculated Best Before month is {calc_ym_display} "
                        f"({dur_val} {dur_unit} from Mfg {mfg_ym[1]:02d}/{mfg_ym[0]:04d})."
                    )
                    return ExpiryAssessmentResult(
                        state=ExpiryState.NOT_EXPIRED.value,
                        date_type=DateType.BEST_BEFORE_DURATION.value,
                        extracted_text=dur_raw,
                        parsed_date=calc_ym_iso,
                        mfg_date=mfg_iso_str,
                        best_before_duration=f"{dur_val} {dur_unit}",
                        explanation=expl,
                        confidence=get_confidence(0.85),
                        reference_date=ref_date_str,
                    )

    # =========================================================================
    # SCENARIO C: Only Manufacturing / Packaging Date Found
    # =========================================================================
    if mfg_dates:
        primary_mfg = mfg_dates[0]
        mfg_display = primary_mfg["date_obj"].strftime("%d/%m/%Y") if primary_mfg["date_obj"] else f"{primary_mfg['year_month'][1]:02d}/{primary_mfg['year_month'][0]:04d}"
        return ExpiryAssessmentResult(
            state=ExpiryState.INCONCLUSIVE.value,
            date_type=DateType.MFG_DATE.value,
            extracted_text=primary_mfg["raw_text"],
            parsed_date=None,
            mfg_date=mfg_iso_str,
            explanation=(
                f"INCONCLUSIVE: Manufacturing date detected ({mfg_display}), but no expiry date, "
                "use-by date, or best-before duration declaration was found on the package."
            ),
            confidence=get_confidence(primary_mfg["confidence"]),
            reference_date=ref_date_str,
        )

    # =========================================================================
    # SCENARIO D: Ambiguous Date Found Without Prefix Keyword
    # =========================================================================
    if ambiguous_dates:
        amb = ambiguous_dates[0]
        amb_display = amb["date_obj"].strftime("%d/%m/%Y") if amb["date_obj"] else amb["raw_text"]
        return ExpiryAssessmentResult(
            state=ExpiryState.INCONCLUSIVE.value,
            date_type=DateType.UNKNOWN.value,
            extracted_text=amb["raw_text"],
            parsed_date=amb["date_obj"].isoformat() if amb["date_obj"] else None,
            mfg_date=None,
            explanation=(
                f"INCONCLUSIVE: Date declaration detected ({amb_display}) without qualifying keyword "
                "(MFG vs EXP vs BEST BEFORE). Multiple interpretations possible."
            ),
            confidence=get_confidence(0.30),
            reference_date=ref_date_str,
        )

    # =========================================================================
    # SCENARIO E: Check for Unreadable or Corrupted Date Pattern
    # =========================================================================
    unreadable_pattern = re.search(
        r"\b(?:EXP(?:IRY)?(?:\s*DATE)?|USE\s*BY(?:\s*DATE)?|BEST\s*BEFORE(?:\s*DATE)?)\b\s*[:\-\.]?\s*[\?\*#_]+",
        text,
        re.IGNORECASE,
    )
    if unreadable_pattern:
        return ExpiryAssessmentResult(
            state=ExpiryState.INCONCLUSIVE.value,
            date_type=None,
            extracted_text=unreadable_pattern.group(0),
            parsed_date=None,
            explanation="INCONCLUSIVE: Date marker detected, but date characters are unreadable or degraded. Date is not guessed.",
            confidence=0.10,
            reference_date=ref_date_str,
        )

    # =========================================================================
    # SCENARIO F: No Date Declarations Detected
    # =========================================================================
    return ExpiryAssessmentResult(
        state=ExpiryState.INCONCLUSIVE.value,
        date_type=None,
        extracted_text=None,
        parsed_date=None,
        explanation="INCONCLUSIVE: No expiry date, use-by date, or best-before declaration detected on package evidence.",
        confidence=0.0,
        reference_date=ref_date_str,
    )
