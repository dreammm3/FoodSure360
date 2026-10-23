"""FoodSure 360 — Product, Batch, and Recall Registry Storage.

Mirrors backend/storage/db.py architecture:
Thread-locked in-memory dictionaries persisted to registry.json.
Provides idempotent initialization of simulated demonstration records.
"""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Dict, List, Optional

REGISTRY_FILE = Path(__file__).resolve().parent / "registry.json"
_lock = Lock()

_products: Dict[str, dict] = {}
_batches: Dict[str, dict] = {}
_recalls: Dict[str, dict] = {}
_qr_index: Dict[str, str] = {}  # qr_identifier -> batch_id


def _persist() -> None:
    data = {
        "products": _products,
        "batches": _batches,
        "recalls": _recalls,
    }
    with open(REGISTRY_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, default=str)


def _load() -> None:
    global _products, _batches, _recalls, _qr_index
    if REGISTRY_FILE.exists():
        try:
            with open(REGISTRY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                _products = data.get("products", {})
                _batches = data.get("batches", {})
                _recalls = data.get("recalls", {})
                _qr_index = {
                    b["qr_identifier"]: b["batch_id"]
                    for b in _batches.values()
                    if "qr_identifier" in b
                }
        except Exception:
            _products = {}
            _batches = {}
            _recalls = {}
            _qr_index = {}


def generate_qr_identifier() -> str:
    """Generate an unpredictable, collision-resistant verification identifier."""
    # Format: FS360-XXXX-XXXX-XXXX (12 random hex characters grouped)
    token = secrets.token_hex(6).upper()
    return f"FS360-{token[:4]}-{token[4:8]}-{token[8:12]}"


def init_demo_dataset(force_reseed: bool = False) -> None:
    """Idempotently initialize simulated demonstration records without duplicates."""
    with _lock:
        now_iso = datetime.now(timezone.utc).isoformat()

        # 1. Demo Product 1: Normal Product (Whole Grain Oats)
        p1_id = "DEMO-PROD-001"
        if p1_id not in _products or force_reseed:
            _products[p1_id] = {
                "product_id": p1_id,
                "name": "Heritage Rolled Oats",
                "brand": "NutriHarvest",
                "category": "PACKAGED_FOOD",
                "manufacturer": "NutriHarvest Milling Foods Ltd., Sector 4, Pune, Maharashtra",
                "ingredients": [
                    "100% Whole Grain Rolled Oats"
                ],
                "declared_allergens": [
                    "Processed in a facility that also handles nuts and wheat"
                ],
                "data_source": "SIMULATED_DEMO_DATA",
                "created_at": now_iso,
                "updated_at": now_iso,
            }

        # Demo Batch 1: Normal Batch with valid future expiry
        b1_id = "DEMO-BATCH-001"
        b1_qr = "FS360-Q7A2-9K1M-DEMO"
        if b1_id not in _batches or force_reseed:
            _batches[b1_id] = {
                "batch_id": b1_id,
                "product_id": p1_id,
                "batch_number": "NH-OATS-2026-B101",
                "manufacturing_date": "2026-01-10",
                "expiry_declaration": "BEST BEFORE 12 MONTHS FROM MANUFACTURE",
                "recall_status": "NO_MATCHING_RECALL",
                "recall_reason": None,
                "qr_identifier": b1_qr,
                "data_source": "SIMULATED_DEMO_DATA",
                "created_at": now_iso,
            }
            _qr_index[b1_qr] = b1_id

        # 2. Demo Product 2: Pita Chips with different ingredients & allergens
        p2_id = "DEMO-PROD-002"
        if p2_id not in _products or force_reseed:
            _products[p2_id] = {
                "product_id": p2_id,
                "name": "Crispy Herb & Garlic Pita Chips",
                "brand": "ArtisanBake",
                "category": "PACKAGED_FOOD",
                "manufacturer": "Artisan Foods Pvt Ltd, Industrial Area, Bengaluru, Karnataka",
                "ingredients": [
                    "Wheat Flour",
                    "Sunflower Oil",
                    "Dried Garlic",
                    "Rosemary",
                    "Sea Salt",
                    "Yeast"
                ],
                "declared_allergens": [
                    "Wheat (Gluten)",
                    "May contain traces of Sesame and Soy"
                ],
                "data_source": "SIMULATED_DEMO_DATA",
                "created_at": now_iso,
                "updated_at": now_iso,
            }

        # Demo Batch 2: Normal Batch with explicit EXP date
        b2_id = "DEMO-BATCH-002"
        b2_qr = "FS360-B4X8-3V9P-DEMO"
        if b2_id not in _batches or force_reseed:
            _batches[b2_id] = {
                "batch_id": b2_id,
                "product_id": p2_id,
                "batch_number": "AB-PITA-2026-G82",
                "manufacturing_date": "2026-03-01",
                "expiry_declaration": "EXP: 2026-11-30",
                "recall_status": "NO_MATCHING_RECALL",
                "recall_reason": None,
                "qr_identifier": b2_qr,
                "data_source": "SIMULATED_DEMO_DATA",
                "created_at": now_iso,
            }
            _qr_index[b2_qr] = b2_id

        # 3. Demo Product 3: Sunflower Oil with active simulated recall
        p3_id = "DEMO-PROD-003"
        if p3_id not in _products or force_reseed:
            _products[p3_id] = {
                "product_id": p3_id,
                "name": "SunGold Pure Sunflower Oil 1L",
                "brand": "SunGold Agro",
                "category": "PACKAGED_FOOD",
                "manufacturer": "SunGold Agro Refineries Ltd., Kakinada, Andhra Pradesh",
                "ingredients": [
                    "Refined Sunflower Oil",
                    "Vitamin A",
                    "Vitamin D"
                ],
                "declared_allergens": [],
                "data_source": "SIMULATED_DEMO_DATA",
                "created_at": now_iso,
                "updated_at": now_iso,
            }

        # Demo Batch 3: Recalled Batch
        b3_id = "DEMO-BATCH-003"
        b3_qr = "FS360-R3C9-7L2W-RECALL"
        b3_reason = "SIMULATED ALERT: Potential packaging seal integrity issue leading to accelerated oxidation. Batch withdrawn by packer as precautionary measure."
        if b3_id not in _batches or force_reseed:
            _batches[b3_id] = {
                "batch_id": b3_id,
                "product_id": p3_id,
                "batch_number": "SG-OIL-2026-R44",
                "manufacturing_date": "2026-02-15",
                "expiry_declaration": "BEST BEFORE 9 MONTHS FROM PACKAGING",
                "recall_status": "RECALLED_BATCH",
                "recall_reason": b3_reason,
                "qr_identifier": b3_qr,
                "data_source": "SIMULATED_DEMO_DATA",
                "created_at": now_iso,
            }
            _qr_index[b3_qr] = b3_id

        # Recall Record for Batch 3
        rec1_id = "REC-SIM-2026-01"
        if rec1_id not in _recalls or force_reseed:
            _recalls[rec1_id] = {
                "recall_id": rec1_id,
                "product_id": p3_id,
                "batch_id": b3_id,
                "batch_number": "SG-OIL-2026-R44",
                "status": "RECALLED_BATCH",
                "reason": b3_reason,
                "severity": "HIGH",
                "initiated_at": "2026-03-10T08:00:00Z",
                "data_source": "SIMULATED_DEMO_DATA",
            }

        # 4. Demo Product 4: Incomplete Record (missing manufacturer, dates, allergens)
        p4_id = "DEMO-PROD-004"
        if p4_id not in _products or force_reseed:
            _products[p4_id] = {
                "product_id": p4_id,
                "name": "Demo Regional Spice Blend (Incomplete Record)",
                "brand": "Spiceworld Demo",
                "category": "PACKAGED_FOOD",
                "manufacturer": None,
                "ingredients": [],
                "declared_allergens": [],
                "data_source": "SIMULATED_DEMO_DATA",
                "created_at": now_iso,
                "updated_at": now_iso,
            }

        b4_id = "DEMO-BATCH-004"
        b4_qr = "FS360-I9N2-4M6K-INCOMPLETE"
        if b4_id not in _batches or force_reseed:
            _batches[b4_id] = {
                "batch_id": b4_id,
                "product_id": p4_id,
                "batch_number": "DEMO-SPICE-INC-01",
                "manufacturing_date": None,
                "expiry_declaration": None,
                "recall_status": "NO_MATCHING_RECALL",
                "recall_reason": None,
                "qr_identifier": b4_qr,
                "data_source": "SIMULATED_DEMO_DATA",
                "created_at": now_iso,
            }
            _qr_index[b4_qr] = b4_id

        _persist()


# Initial load from disk or initialize demo dataset
_load()
if not _products:
    init_demo_dataset()


def get_product(product_id: str) -> Optional[dict]:
    with _lock:
        return _products.get(product_id)


def get_batch(batch_id: str) -> Optional[dict]:
    with _lock:
        return _batches.get(batch_id)


def get_batch_by_qr_identifier(qr_identifier: str) -> Optional[dict]:
    with _lock:
        clean_id = qr_identifier.strip().upper() if qr_identifier else ""
        batch_id = _qr_index.get(clean_id)
        if batch_id:
            return _batches.get(batch_id)
        # Fallback check across all batches
        for b in _batches.values():
            if b.get("qr_identifier", "").strip().upper() == clean_id:
                return b
        return None


def list_products() -> List[dict]:
    with _lock:
        return list(_products.values())


def list_batches() -> List[dict]:
    with _lock:
        return list(_batches.values())


def is_identifier_unique(qr_identifier: str) -> bool:
    with _lock:
        clean_id = qr_identifier.strip().upper() if qr_identifier else ""
        return clean_id not in _qr_index


def save_product(product_data: dict) -> dict:
    with _lock:
        p_id = product_data.get("product_id")
        if not p_id:
            raise ValueError("product_id is required")
        _products[p_id] = product_data
        _persist()
        return product_data


def save_batch(batch_data: dict) -> dict:
    with _lock:
        b_id = batch_data.get("batch_id")
        qr_id = batch_data.get("qr_identifier")
        if not b_id or not qr_id:
            raise ValueError("batch_id and qr_identifier are required")
        _batches[b_id] = batch_data
        _qr_index[qr_id.strip().upper()] = b_id
        _persist()
        return batch_data


def get_recalls_for_batch(
    product_id: str,
    batch_id: Optional[str] = None,
    batch_number: Optional[str] = None,
) -> List[dict]:
    """Retrieve matching active recalls for product and batch."""
    with _lock:
        matches = []
        for rec in _recalls.values():
            if rec.get("product_id") != product_id:
                continue
            # Must match batch_id or batch_number if specified
            rec_bid = rec.get("batch_id")
            rec_bnum = rec.get("batch_number")
            matched = False
            if batch_id and rec_bid and rec_bid == batch_id:
                matched = True
            elif batch_number and rec_bnum and rec_bnum == batch_number:
                matched = True
            elif not rec_bid and not rec_bnum:
                # Product-wide recall
                matched = True

            if matched and rec.get("status") == "RECALLED_BATCH":
                matches.append(rec)
        return matches


def create_product(
    name: str,
    brand: str,
    category: str = "PACKAGED_FOOD",
    manufacturer: Optional[str] = None,
    ingredients: Optional[List[str]] = None,
    declared_allergens: Optional[List[str]] = None,
    data_source: str = "MANUFACTURER_PORTAL",
) -> dict:
    """Register a new product in the registry."""
    with _lock:
        now_iso = datetime.now(timezone.utc).isoformat()
        product_id = f"PROD-{secrets.token_hex(4).upper()}"
        product_data = {
            "product_id": product_id,
            "name": name.strip(),
            "brand": brand.strip(),
            "category": category.strip().upper(),
            "manufacturer": manufacturer.strip() if manufacturer else None,
            "ingredients": ingredients or [],
            "declared_allergens": declared_allergens or [],
            "data_source": data_source,
            "created_at": now_iso,
            "updated_at": now_iso,
        }
        _products[product_id] = product_data
        _persist()
        return product_data


def create_batch(
    product_id: str,
    batch_number: str,
    manufacturing_date: Optional[str] = None,
    expiry_declaration: Optional[str] = None,
    notes: Optional[str] = None,
    data_source: str = "MANUFACTURER_PORTAL",
) -> dict:
    """Create a new batch for an existing product and generate a unique QR identifier."""
    with _lock:
        if product_id not in _products:
            raise ValueError(f"Product '{product_id}' not found in registry.")

        now_iso = datetime.now(timezone.utc).isoformat()
        batch_id = f"BATCH-{secrets.token_hex(4).upper()}"

        # Generate unique unpredictable QR verification identifier
        qr_ident = None
        for _ in range(100):
            cand = generate_qr_identifier()
            if cand not in _qr_index:
                qr_ident = cand
                break
        if not qr_ident:
            qr_ident = f"FS360-{secrets.token_hex(8).upper()}"

        batch_data = {
            "batch_id": batch_id,
            "product_id": product_id,
            "batch_number": batch_number.strip().upper(),
            "manufacturing_date": manufacturing_date.strip() if manufacturing_date else None,
            "expiry_declaration": expiry_declaration.strip() if expiry_declaration else None,
            "recall_status": "NO_MATCHING_RECALL",
            "recall_reason": None,
            "qr_identifier": qr_ident,
            "data_source": data_source,
            "created_at": now_iso,
            "notes": notes,
        }
        _batches[batch_id] = batch_data
        _qr_index[qr_ident] = batch_id
        _persist()
        return batch_data


def get_registry_stats() -> dict:
    """Retrieve aggregate statistics for the manufacturer overview dashboard."""
    with _lock:
        total_products = len(_products)
        total_batches = len(_batches)
        total_qr_codes = len(_qr_index)
        recalled_count = sum(1 for b in _batches.values() if b.get("recall_status") == "RECALLED_BATCH")
        incomplete_count = 0
        for b in _batches.values():
            has_dates = bool(b.get("manufacturing_date") or b.get("expiry_declaration"))
            prod = _products.get(b.get("product_id"))
            has_mfg = bool(prod and prod.get("manufacturer"))
            has_ing = bool(prod and prod.get("ingredients") and len(prod["ingredients"]) > 0)
            if (not has_dates and not has_mfg and not has_ing) or "INCOMPLETE" in b.get("qr_identifier", ""):
                incomplete_count += 1

        return {
            "total_products": total_products,
            "total_batches": total_batches,
            "total_qr_codes": total_qr_codes,
            "incomplete_batches": incomplete_count,
            "recalled_batches": recalled_count,
        }

