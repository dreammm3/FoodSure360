"""FoodSure 360 — QR Identifier Generation and Code Rendering Service.

Requirements:
- Unpredictable, unique verification identifiers.
- Encodes only the opaque verification identifier or standard URL, NOT the full product record.
- Generates standard PNG image bytes and base64 Data URIs.
- Idempotent: repeated calls never alter an existing identifier or duplicate records.
"""
from __future__ import annotations

import base64
import io
import os
import re
from typing import Optional, Tuple

import qrcode
from qrcode.image.pil import PilImage

try:
    from backend.storage import registry
except ImportError:
    from storage import registry


def get_configured_base_url() -> Optional[str]:
    """Retrieve base URL from environment configuration if defined.
    
    Checks FOODSURE_BASE_URL first, then BASE_URL.
    """
    env_base = os.getenv("FOODSURE_BASE_URL") or os.getenv("BASE_URL")
    if env_base and env_base.strip():
        return env_base.strip().rstrip("/")
    return None


def build_verification_url(token: str, base_url: Optional[str] = None) -> str:
    """Build a complete, navigable verification URL for the given token.
    
    Precedence:
    1. Explicit base_url passed from caller (e.g. client origin or request Host header).
    2. FOODSURE_BASE_URL or BASE_URL environment variable.
    3. Fallback relative URL path '/verify.html?token={token}'.
    """
    clean_token = normalize_identifier(token)
    effective_base = (base_url or "").strip().rstrip("/")
    if not effective_base:
        effective_base = get_configured_base_url() or ""

    if effective_base:
        return f"{effective_base}/verify.html?token={clean_token}"
    return f"/verify.html?token={clean_token}"


def normalize_identifier(identifier: str) -> str:
    """Normalize and sanitize a verification identifier.
    
    Removes leading/trailing whitespace, converts to uppercase,
    and strips URL wrappers if a full verification URL was scanned.
    """
    if not identifier:
        return ""
    clean = identifier.strip()
    # If a full URL is passed (e.g. /verify.html?token=FS360-XYZ or /verify.html?code=FS360-XYZ)
    if "token=" in clean:
        clean = clean.split("token=")[-1].split("&")[0].split("#")[0]
    elif "code=" in clean:
        clean = clean.split("code=")[-1].split("&")[0].split("#")[0]
    elif "id=" in clean:
        clean = clean.split("id=")[-1].split("&")[0].split("#")[0]
    elif "/verify/" in clean:
        clean = clean.split("/verify/")[-1].split("?")[0].split("#")[0]
    elif clean.startswith("FS360:"):
        clean = clean[len("FS360:"):]

    return clean.strip().upper()


def validate_identifier_format(identifier: str) -> Tuple[bool, Optional[str]]:
    """Validate identifier length and permitted characters.
    
    Permits alphanumeric characters, dashes, and underscores between 4 and 64 chars.
    """
    if not identifier:
        return False, "Identifier is empty."
    if len(identifier) < 4 or len(identifier) > 64:
        return False, f"Identifier length {len(identifier)} is out of valid range (4-64 characters)."
    if not re.match(r"^[A-Z0-9\-_]+$", identifier):
        return False, "Identifier contains invalid characters. Only alphanumeric characters, dashes, and underscores are permitted."
    return True, None


def create_unique_qr_identifier() -> str:
    """Generate an unpredictable, cryptographically random, collision-resistant identifier."""
    for _ in range(100):
        ident = registry.generate_qr_identifier()
        if registry.is_identifier_unique(ident):
            return ident
    # Fallback to longer token if multiple collisions occur
    import secrets
    return f"FS360-{secrets.token_hex(8).upper()}"


def render_qr_image_bytes(payload: str, box_size: int = 10, border: int = 2) -> bytes:
    """Render a standard PNG QR code image encoding the given payload."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=box_size,
        border=border,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0f172a", back_color="#ffffff")

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def render_qr_data_uri(payload: str, box_size: int = 8, border: int = 2) -> str:
    """Render a QR code as a base64-encoded PNG Data URI for direct HTML display."""
    img_bytes = render_qr_image_bytes(payload, box_size=box_size, border=border)
    b64_str = base64.b64encode(img_bytes).decode("ascii")
    return f"data:image/png;base64,{b64_str}"


def get_batch_qr_code(batch_id: str, base_url: Optional[str] = None) -> Optional[dict]:
    """Retrieve or safely generate QR code data for a registered batch without mutating existing IDs.
    
    Encodes the complete navigable verification URL into the QR payload so mobile cameras
    open the verification page directly upon scanning.
    """
    batch = registry.get_batch(batch_id)
    if not batch:
        return None

    qr_id = batch.get("qr_identifier")
    if not qr_id:
        qr_id = create_unique_qr_identifier()
        batch["qr_identifier"] = qr_id
        registry.save_batch(batch)

    # Build complete navigable verification URL
    verification_url = build_verification_url(qr_id, base_url=base_url)

    # Encode the full verification URL in the QR code payload so phones recognize it as a URL
    payload = verification_url
    data_uri = render_qr_data_uri(payload)

    return {
        "batch_id": batch["batch_id"],
        "batch_number": batch.get("batch_number"),
        "product_id": batch.get("product_id"),
        "qr_identifier": qr_id,
        "qr_payload": payload,
        "verification_url": verification_url,
        "qr_image_data_uri": data_uri,
        "data_source": batch.get("data_source", "SIMULATED_DEMO_DATA"),
    }
