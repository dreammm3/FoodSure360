"""Geometry-aware label-to-value association for packaged-food OCR tokens.

Purpose
-------
PaddleOCR returns spatially-positioned text tokens. On real food packages, a
declaration label (e.g. "PKD:") and its stamped value (e.g. "29AUG26") are
often printed far apart — in separate columns, on separate lines, or with
intervening text. A flat string join loses all spatial context.

This module works with the structured token list produced by ocr.py and
associates label tokens with their most plausible value tokens using reading
order and bounding-box geometry. It does NOT run OCR again.

Token format (per token dict produced by run_ocr_with_tokens)
-------------------------------------------------------------
{
    "text":       str,          # OCR-recognized text
    "x":          float,        # left edge in original-image pixels
    "y":          float,        # top edge in original-image pixels
    "w":          float,        # bounding-box width
    "h":          float,        # bounding-box height
    "confidence": float,        # PaddleOCR recognition score 0.0-1.0
}

Association algorithm
---------------------
1. Classify every token as a LABEL, a VALUE candidate, or NEUTRAL.
2. For each LABEL token identified for a target field:
   a. Collect all VALUE candidates whose type is compatible with that field.
   b. Score each candidate using four geometry factors:
      - same_line_bonus: candidate Y-centre is within one line-height of
        the label Y-centre (strongly preferred).
      - right_of_label_bonus: candidate left-edge is to the right of the
        label right-edge (standard left-to-right reading).
      - below_label_bonus: candidate is directly below the label within a
        column-width tolerance (handles stacked stamp / label layouts).
      - distance_penalty: raw pixel distance between bounding-box centres,
        scaled by image diagonal for layout independence.
   c. Reject any candidate that is geometrically closer to a different,
      incompatible label (competing-label exclusion).
   d. If the best candidate score exceeds the minimum threshold, accept it.
      Otherwise return UNCLEAR.
3. Among all accepted candidates for a single field, verify they are
   internally consistent (same value). If they conflict, return UNCLEAR.

Important limitations
---------------------
- Scores are heuristic geometric weights, not calibrated probabilities.
- A format-compatible value is never assigned to a field solely because it
  looks right; a label association is required.
- When evidence is genuinely ambiguous, UNCLEAR is returned explicitly.
- Batch codes that look like dates are not assigned to date fields unless
  the nearest label unambiguously identifies them as dates.
"""
from __future__ import annotations

import re
import math
from typing import Optional


# ---------------------------------------------------------------------------
# Label vocabularies
# ---------------------------------------------------------------------------

LABEL_PATTERNS: dict[str, list[str]] = {
    "MRP": [
        r"^M\.?R\.?P\.?:?$",
        r"^MAX(?:IMUM)?\s*RETAIL\s*PRICE:?$",
        r"^MRP\s*RS\.?:?$",
    ],
    "NET_QUANTITY": [
        r"^NET\s*(?:WT\.?|WEIGHT|QTY\.?|QUANTITY|CONTENTS?|VOL\.?|VOLUME):?$",
        r"^N\.?W\.?:?$",
        r"^NETW(?:T)?:?$",
        r"^NET\s*MEASURE:?$",
    ],
    "MFG_DATE": [
        r"^(?:MFG|MFD)\.?(?:\s*DATE)?:?$",
        r"^MANUFACTURING\s*(?:DATE)?:?$",
        r"^MANUFACTURED\s*(?:ON|DATE)?:?$",
        r"^PKD\.?(?:\s*(?:DATE|ON))?:?$",
        r"^PACKED\s*(?:ON|DATE)?:?$",
        r"^DATE\s*OF\s*(?:MFG|PKD|PACKING):?$",
        r"^PROD(?:UCTION)?\s*DATE:?$",
    ],
    "EXPIRY_DATE": [
        r"^EXP(?:IRY)?\.?(?:\s*DATE)?:?$",
        r"^EXPIRATION\s*(?:DATE)?:?$",
        r"^USE\s*BY(?:\s*DATE)?:?$",
        r"^USE\s*BEFORE:?$",
        r"^BEST\s*BEFORE(?:\s*DATE)?:?$",
        r"^B\.?B\.?:?$",
    ],
    "BATCH_NO": [
        r"^B\.?\s*NO\.?:?$",
        r"^BATCH\s*(?:NO|NUMBER)?\.?:?$",
        r"^LOT\s*(?:NO|NUMBER)?\.?:?$",
        r"^BATCH:?$",
    ],
    "MANUFACTURER": [
        r"^MANUFACTURED\s*(?:AND|&)?\s*(?:PACKED|MARKETED)?\s*BY:?$",
        r"^MANUFACTURER:?$",
        r"^MFD\.?(?:\s*(?:AND|&)?\s*(?:PACKED|MARKETED))?\s*BY:?$",
        r"^MFG\.?(?:\s*(?:AND|&)?\s*(?:PACKED|MARKETED))?\s*BY:?$",
        r"^MARKETED\s*BY:?$",
        r"^PACKED\s*(?:AND|&)?\s*(?:MARKETED)?\s*BY:?$",
        r"^MFRD?\.?\s*BY:?$",
        r"^PRODUCED\s*BY:?$",
    ],
    "COUNTRY_OF_ORIGIN": [
        r"^COUNTRY\s*OF\s*ORIGIN:?$",
        r"^MADE\s*IN:?$",
        r"^PRODUCT\s*OF:?$",
        r"^PRODUCE\s*OF:?$",
    ],
    "FSSAI_LIC": [
        r"^FSSAI\s*(?:LIC(?:ENCE|ENSE)?\.?\s*(?:NO|NUMBER)?\.?)?:?$",
        r"^LIC\.?\s*NO\.?:?$",
    ],
}

_COMPILED_LABEL: dict[str, list[re.Pattern]] = {
    field: [re.compile(p, re.IGNORECASE) for p in pats]
    for field, pats in LABEL_PATTERNS.items()
}

# ---------------------------------------------------------------------------
# Value candidate patterns
# ---------------------------------------------------------------------------

_DATE_RE = re.compile(
    r"""
    (?:
        [0-3]?\d[\-\/\.\s]?
        (?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)
        [\-\/\.\s]?(?:\d{2}|\d{4})
    |
        [0-3]?\d[\-\/\.][0-1]?\d[\-\/\.](?:\d{2}|\d{4})
    |
        [0-1]?\d[\-\/\.]\d{4}
    |
        [0-3]\d(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)\d{4}
    |
        [0-3]\d(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)\d{2}
    )
    """,
    re.IGNORECASE | re.VERBOSE,
)

_QTY_RE = re.compile(
    r"^\s*\d+(?:\.\d+)?\s*(?:G|GM|GMS|GRAM|GRAMS|KG|KGS|KILOGRAM|KILOGRAMS|MG|MGS|MILLIGRAM|MILLIGRAMS|ML|MLS|MILLILITRE|MILLILITRES|MILLILITER|MILLILITERS|L|LTR|LTRS|LITRE|LITRES|LITER|LITERS)\s*$",
    re.IGNORECASE,
)

_COMPOUND_NET_QTY_RE = re.compile(
    r"""
    ^\s*
    (NET\s*(?:WT\.?|WEIGHT|QTY\.?|QUANTITY|CONTENTS?|VOL\.?|VOLUME):?|N\.?W\.?:?|NETW(?:T)?:?|NET\s*MEASURE:?)
    \s*[:\-.]?\s*
    (\d+(?:\.\d+)?\s*(?:G|GM|GMS|GRAM|GRAMS|KG|KGS|MG|ML|MLS|L|LTR|LTRS|LITRE|LITRES))\b
    """,
    re.IGNORECASE | re.VERBOSE,
)

_COMPOUND_MRP_RE = re.compile(
    r"""
    ^\s*
    (MRP|M\.?R\.?P\.?|MAX(?:IMUM)?\s*RETAIL\s*PRICE)
    \s*[:\-.]?\s*
    ((?:RS\.?|₹|INR)?\s*\d+(?:\.\d{1,2})?)
    \s*$
    """,
    re.IGNORECASE | re.VERBOSE,
)

_PRICE_RE = re.compile(
    r"^\s*(?:RS\.?|₹|INR)?\s*\d+(?:\.\d{1,2})?\s*(?:RS\.?|₹|INR)?\s*$",
    re.IGNORECASE,
)

_COUNTRY_RE = re.compile(r"^[A-Za-z][A-Za-z ]{1,24}$")

_BATCH_RE = re.compile(r"^[A-Z0-9][A-Z0-9\-\/\.]{3,19}$", re.IGNORECASE)

_NOISE_RE = re.compile(
    r"""
    ^\s*(?:
        ENERGY|KCAL|CALORIES|PROTEIN|CARBOHYDRATE|FAT|SODIUM|SUGAR|
        FIBRE|FIBER|SATURATED|TRANS|CHOLESTEROL|VITAMIN|MINERAL|
        INGREDIENTS|ALLERGEN|CONTAINS|MAY|STORAGE|DIRECTIONS|USAGE|
        FSSAI|LICENSE|LICENCE|
        FOR|BY|OF|THE|AND|OR|IN|AT|TO|FROM
    )\b
    """,
    re.IGNORECASE | re.VERBOSE,
)

_FIELD_VALUE_TYPES: dict[str, str] = {
    "MRP": "price",
    "NET_QUANTITY": "quantity",
    "MFG_DATE": "date",
    "EXPIRY_DATE": "date",
    "BATCH_NO": "batch",
    "MANUFACTURER": "text",
    "COUNTRY_OF_ORIGIN": "country",
    "FSSAI_LIC": "text",
}

_MIN_SCORE_THRESHOLD = 0.25
_COMPETING_MARGIN = 0.10


# ---------------------------------------------------------------------------
# Token classification helpers
# ---------------------------------------------------------------------------

def _classify_token_as_label(text: str) -> Optional[str]:
    """Return field name if token text matches a known label, else None."""
    stripped = text.strip()
    for field, patterns in _COMPILED_LABEL.items():
        for pat in patterns:
            if pat.match(stripped):
                return field
    return None


def _token_is_date(text: str) -> bool:
    t = text.strip()
    return bool(_DATE_RE.search(t)) and not _PRICE_RE.match(t)


def _token_is_quantity(text: str) -> bool:
    return bool(_QTY_RE.match(text.strip()))


def _token_is_price(text: str) -> bool:
    return bool(_PRICE_RE.match(text.strip()))


def _token_is_country(text: str) -> bool:
    t = text.strip()
    return bool(_COUNTRY_RE.match(t)) and len(t) >= 3 and not _token_is_date(t)


def _token_is_batch(text: str) -> bool:
    t = text.strip()
    return bool(_BATCH_RE.match(t)) and not _token_is_date(t)


def _token_is_noise(text: str) -> bool:
    return bool(_NOISE_RE.match(text.strip()))


def _value_type_for_field(field: str) -> str:
    return _FIELD_VALUE_TYPES.get(field, "text")


def _token_matches_value_type(text: str, vtype: str) -> bool:
    if _token_is_noise(text):
        return False
    if vtype == "date":
        return _token_is_date(text)
    if vtype == "quantity":
        return _token_is_quantity(text)
    if vtype == "price":
        return _token_is_price(text)
    if vtype == "country":
        return _token_is_country(text)
    if vtype == "batch":
        return _token_is_batch(text) or _token_is_date(text)
    stripped = text.strip()
    return len(stripped) > 2 and _classify_token_as_label(stripped) is None


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------

def _centre(tok: dict) -> tuple[float, float]:
    return tok["x"] + tok["w"] / 2.0, tok["y"] + tok["h"] / 2.0


def _line_height(tokens: list[dict]) -> float:
    heights = sorted(t["h"] for t in tokens if t["h"] > 0)
    if not heights:
        return 20.0
    return heights[len(heights) // 2]


def _image_diagonal(tokens: list[dict]) -> float:
    if not tokens:
        return 1000.0
    max_x = max(t["x"] + t["w"] for t in tokens)
    max_y = max(t["y"] + t["h"] for t in tokens)
    return math.sqrt(max_x ** 2 + max_y ** 2) or 1000.0


def _euclidean(cx1: float, cy1: float, cx2: float, cy2: float) -> float:
    return math.sqrt((cx2 - cx1) ** 2 + (cy2 - cy1) ** 2)


def _association_score(
    label_tok: dict,
    value_tok: dict,
    line_h: float,
    img_diag: float,
) -> float:
    """
    Compute a heuristic association score (higher = better match).

    This score combines geometric factors. It is NOT a probability and must
    not be presented to users as a confidence level.

    Factors:
    - dist_score:    proximity between centres, normalised by image diagonal.
    - same_line:     value Y-centre within 1.2 * line_h of label Y-centre.
    - right_bonus:   value is to the right of the label on the same line.
    - below_bonus:   value is directly below the label within label column.
    """
    lx, ly = _centre(label_tok)
    vx, vy = _centre(value_tok)

    dist = _euclidean(lx, ly, vx, vy)
    norm_dist = dist / img_diag
    dist_score = max(0.0, 1.0 - 2.5 * norm_dist)

    same_line = abs(vy - ly) <= 1.2 * line_h
    same_line_bonus = 0.35 if same_line else 0.0

    right_of = value_tok["x"] >= label_tok["x"] + label_tok["w"] - 5
    right_bonus = 0.25 if right_of and same_line else 0.0

    label_col_left = label_tok["x"] - 0.5 * label_tok["w"]
    label_col_right = label_tok["x"] + 1.5 * label_tok["w"]
    below_label = (
        vy > ly + 0.5 * line_h
        and vy < ly + 4.0 * line_h
        and label_col_left <= vx <= label_col_right
    )
    below_bonus = 0.20 if below_label and not same_line else 0.0

    return dist_score + same_line_bonus + right_bonus + below_bonus


# ---------------------------------------------------------------------------
# AssociationResult
# ---------------------------------------------------------------------------

class AssociationResult:
    """Result of attempting to associate a label with a value token."""
    __slots__ = ("field", "state", "raw_text", "bounding_box", "method")

    def __init__(
        self,
        field: str,
        state: str,
        raw_text: Optional[str] = None,
        bounding_box: Optional[list] = None,
        method: Optional[str] = None,
    ):
        self.field = field
        self.state = state        # "FOUND" | "MISSING" | "UNCLEAR"
        self.raw_text = raw_text
        self.bounding_box = bounding_box
        self.method = method      # internal diagnostic only, not surfaced to API

    def __repr__(self) -> str:
        return f"AssociationResult({self.field}, {self.state}, {self.raw_text!r})"


# ---------------------------------------------------------------------------
# Multi-token label merging
# ---------------------------------------------------------------------------

def merge_adjacent_label_tokens(tokens: list[dict]) -> list[dict]:
    """
    Return an augmented token list where multi-word labels have been merged.

    For each run of 2-3 consecutive tokens whose combined text matches a label
    pattern, insert a virtual merged token. Original tokens are kept so they
    remain eligible as value candidates in isolation.
    """
    if not tokens:
        return tokens

    line_h = _line_height(tokens)
    additions: list[dict] = []

    for window in (2, 3, 4, 5):
        for i in range(len(tokens) - window + 1):
            run = tokens[i: i + window]

            ys = [t["y"] for t in run]
            if max(ys) - min(ys) > line_h * 1.0:
                continue

            too_far = False
            for j in range(len(run) - 1):
                gap = run[j + 1]["x"] - (run[j]["x"] + run[j]["w"])
                if gap > run[j]["w"] * 3:
                    too_far = True
                    break
            if too_far:
                continue

            combined_text = " ".join(t["text"] for t in run)
            matched_field = _classify_token_as_label(combined_text)
            if matched_field:
                x0 = min(t["x"] for t in run)
                y0 = min(t["y"] for t in run)
                x1 = max(t["x"] + t["w"] for t in run)
                y1 = max(t["y"] + t["h"] for t in run)
                additions.append({
                    "text": combined_text,
                    "x": x0,
                    "y": y0,
                    "w": x1 - x0,
                    "h": y1 - y0,
                    "confidence": min(t["confidence"] for t in run),
                })

    # Decompose compound tokens where declaration label and value are merged into a single token
    # e.g. "NET WEIGHT: 24g", "NET WT. 50 g", "NET QTY 1 kg", "MRP: ₹5.00"
    for tok in tokens:
        txt = tok["text"].strip()
        # Net Quantity compound token
        mq = _COMPOUND_NET_QTY_RE.search(txt)
        if mq:
            label_text = mq.group(1).strip()
            val_text = mq.group(2).strip()
            half_w = max(1.0, tok["w"] * 0.45)
            rem_w = max(1.0, tok["w"] * 0.55)
            additions.append({
                "text": label_text,
                "x": tok["x"],
                "y": tok["y"],
                "w": half_w,
                "h": tok["h"],
                "confidence": tok["confidence"],
            })
            additions.append({
                "text": val_text,
                "x": tok["x"] + half_w,
                "y": tok["y"],
                "w": rem_w,
                "h": tok["h"],
                "confidence": tok["confidence"],
            })
        # MRP compound token
        mm = _COMPOUND_MRP_RE.search(txt)
        if mm:
            label_text = mm.group(1).strip()
            val_text = mm.group(2).strip()
            half_w = max(1.0, tok["w"] * 0.45)
            rem_w = max(1.0, tok["w"] * 0.55)
            additions.append({
                "text": label_text,
                "x": tok["x"],
                "y": tok["y"],
                "w": half_w,
                "h": tok["h"],
                "confidence": tok["confidence"],
            })
            additions.append({
                "text": val_text,
                "x": tok["x"] + half_w,
                "y": tok["y"],
                "w": rem_w,
                "h": tok["h"],
                "confidence": tok["confidence"],
            })

    return tokens + additions


# ---------------------------------------------------------------------------
# Main association function
# ---------------------------------------------------------------------------

def associate_labels(
    tokens: list[dict],
    target_fields: Optional[list[str]] = None,
) -> dict[str, AssociationResult]:
    """
    Associate declaration labels with candidate value tokens.

    Parameters
    ----------
    tokens : list[dict]
        Structured token list from run_ocr_with_tokens.
    target_fields : list[str] | None
        Fields to associate. Defaults to all known fields in LABEL_PATTERNS.

    Returns
    -------
    dict[str, AssociationResult]
        One result per field with state "FOUND", "UNCLEAR", or "MISSING".

    Notes
    -----
    - Does not modify the tokens list or run any IO.
    - UNCLEAR means evidence exists but the association is ambiguous.
    - MISSING means no plausible label or value candidate was found.
    - The internal 'method' attribute is a diagnostic string, not an API field.
    """
    if not tokens:
        return {}

    fields = target_fields or list(LABEL_PATTERNS.keys())

    # Merge multi-word labels before processing
    augmented = merge_adjacent_label_tokens(tokens)

    line_h = _line_height(augmented)
    img_diag = _image_diagonal(augmented)

    # Step 1: Identify label token positions for each field
    field_label_tokens: dict[str, list[dict]] = {f: [] for f in fields}
    label_token_set: set[int] = set()  # ids of tokens that are labels
    for tok in augmented:
        matched_field = _classify_token_as_label(tok["text"])
        if matched_field and matched_field in fields:
            field_label_tokens[matched_field].append(tok)
            label_token_set.add(id(tok))

    # Flat list of (field, label_token) for competing-label checks
    all_label_tokens: list[tuple[str, dict]] = [
        (f, lt) for f, lts in field_label_tokens.items() for lt in lts
    ]

    results: dict[str, AssociationResult] = {}

    for field in fields:
        label_tokens = field_label_tokens.get(field, [])
        vtype = _value_type_for_field(field)

        if not label_tokens:
            results[field] = AssociationResult(field=field, state="MISSING", method="no_label")
            continue

        # Candidate tokens: correct value type, not a label
        candidates = [
            tok for tok in augmented
            if id(tok) not in label_token_set
            and _token_matches_value_type(tok["text"], vtype)
        ]

        if vtype == "quantity":
            # Exclude nutritional table entries, ingredient percentages, and serving sizes
            filtered_cands = []
            for cand in candidates:
                cand_y = cand["y"]
                is_nutritional = False
                for other in augmented:
                    if abs(other["y"] - cand_y) <= 1.0 * line_h:
                        if re.search(r"\b(PROTEIN|CARBOHYDRATE|CARBS|FAT|SUGAR|SODIUM|CHOLESTEROL|FIBRE|FIBER|ENERGY|KCAL|CALORIES|SERVING|SERVE|PER\s*100|PER\s*G|USP)\b", other["text"], re.IGNORECASE):
                            is_nutritional = True
                            break
                if not is_nutritional:
                    filtered_cands.append(cand)
            candidates = filtered_cands

        if not candidates:
            results[field] = AssociationResult(field=field, state="MISSING", method="no_candidates")
            continue

        # Step 2: Score each candidate against this field's labels
        candidate_scores: list[tuple[float, dict]] = []
        for cand in candidates:
            best_label_score = max(
                _association_score(lt, cand, line_h, img_diag)
                for lt in label_tokens
            )
            candidate_scores.append((best_label_score, cand))

        candidate_scores.sort(key=lambda x: x[0], reverse=True)

        # Step 3: Competing-label exclusion
        accepted: list[tuple[float, dict]] = []
        for score, cand in candidate_scores:
            if score < _MIN_SCORE_THRESHOLD:
                continue

            competing_scores = [
                _association_score(lt, cand, line_h, img_diag)
                for other_field, lt in all_label_tokens
                if other_field != field
            ]
            best_competing = max(competing_scores) if competing_scores else 0.0

            if best_competing > score - _COMPETING_MARGIN:
                # Another label has a comparably strong claim — skip
                continue

            accepted.append((score, cand))

        if not accepted:
            results[field] = AssociationResult(field=field, state="UNCLEAR", method="contested")
            continue

        if field == "MANUFACTURER":
            # For manufacturer/packer, tokens on the same line or immediately adjacent lines
            # form a multi-token company name rather than rival ambiguous values
            cand_tokens = [c for _, c in accepted]
            first_cand = cand_tokens[0]
            # Group tokens that are on the same line or immediate continuation line
            mfg_line_tokens = [
                c for c in cand_tokens
                if abs(c["y"] - first_cand["y"]) <= 1.8 * line_h
                and not _classify_token_as_label(c["text"])
            ]
            # Sort in standard reading order (top-to-bottom, left-to-right)
            mfg_line_tokens.sort(key=lambda t: (round(t["y"] / max(1.0, line_h)), t["x"]))
            
            # Filter out obvious website / email / customer care noise if appended
            filtered_tokens = []
            for t in mfg_line_tokens:
                txt = t["text"].strip()
                if re.search(r"@|www\.|\.com\b|\.in\b|customer\s*care|consumer\s*care|toll\s*free", txt, re.IGNORECASE):
                    break
                filtered_tokens.append(t)
            
            if not filtered_tokens:
                filtered_tokens = [first_cand]

            full_mfg_text = " ".join(t["text"].strip() for t in filtered_tokens).strip(" ,.-:")
            tok_bb = [
                min(t["x"] for t in filtered_tokens),
                min(t["y"] for t in filtered_tokens),
                max(t["x"] + t["w"] for t in filtered_tokens),
                max(t["y"] + t["h"] for t in filtered_tokens),
            ]
            results[field] = AssociationResult(
                field=field,
                state="FOUND",
                raw_text=full_mfg_text,
                bounding_box=tok_bb,
                method="geometry_multi_token",
            )
            continue

        # Step 4: Consistency check — multiple distinct high-scoring candidates for scalar fields
        top_score, top_cand = accepted[0]
        rivals = [
            (s, c) for s, c in accepted[1:]
            if s > top_score - _COMPETING_MARGIN
            and c["text"].strip().upper() != top_cand["text"].strip().upper()
        ]

        if rivals:
            results[field] = AssociationResult(field=field, state="UNCLEAR", method="ambiguous_values")
            continue

        tok_bb = [
            top_cand["x"], top_cand["y"],
            top_cand["x"] + top_cand["w"],
            top_cand["y"] + top_cand["h"],
        ]
        results[field] = AssociationResult(
            field=field,
            state="FOUND",
            raw_text=top_cand["text"].strip(),
            bounding_box=tok_bb,
            method="geometry",
        )

    return results
