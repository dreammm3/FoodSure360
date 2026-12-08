"""Pydantic models — keep in sync with API_CONTRACT.md."""
from __future__ import annotations
from datetime import datetime
from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field


class ViewType(str, Enum):
    FRONT = "FRONT"
    BACK = "BACK"
    LEFT_SIDE = "LEFT_SIDE"
    RIGHT_SIDE = "RIGHT_SIDE"
    TOP = "TOP"
    BOTTOM = "BOTTOM"
    CLOSE_UP = "CLOSE_UP"
    OTHER = "OTHER"


class Verdict(str, Enum):
    COMPLIANT = "COMPLIANT"
    POTENTIAL_NON_COMPLIANCE = "POTENTIAL_NON_COMPLIANCE"
    INCONCLUSIVE = "INCONCLUSIVE"


class SessionCreateRequest(BaseModel):
    category: str = Field(..., description="e.g. PACKAGED_FOOD or packaged_food")
    inspector_id: Optional[str] = Field("INSP-402", description="Inspector ID")
    location: Optional[str] = Field("Field Inspection", description="Inspection location")
    product_identifier: Optional[str] = Field("Package-Batch-101", description="Product identifier / Batch ID")
    rule_version: Optional[str] = Field("1.0.0", description="Rule set version")
    metadata: Optional[dict] = Field(default_factory=dict, description="Additional inspection metadata")


class DeclarationItem(BaseModel):
    raw_text: Optional[str] = None
    value: Optional[str] = None
    normalized_value: Optional[object] = None
    unit: Optional[str] = None
    confidence: float = 1.0
    state: str = "FOUND"
    bounding_box: Optional[list] = None

    def __getitem__(self, item: str):
        return getattr(self, item)

    def get(self, item: str, default=None):
        return getattr(self, item, default)


class RuleFinding(BaseModel):
    rule_id: str
    requirement: str
    status: str
    evidence_image_id: Optional[str] = ""
    explanation: str


class RuleEvaluationResult(BaseModel):
    session_id: Optional[str] = None
    rule_version: str
    findings: list[dict]
    summary: dict[str, int]
    verdict: str
    verdict_reason: str
    coverage: Optional[dict] = None
    missing_evidence: Optional[list] = None
    measurements: Optional[list] = None
    evidence_hash: Optional[str] = None
    evaluated_at: Optional[str] = None

    def __getitem__(self, item: str):
        return getattr(self, item)

    def get(self, item: str, default=None):
        return getattr(self, item, default)


class ExpiryState(str, Enum):
    EXPIRED = "EXPIRED"
    NOT_EXPIRED = "NOT_EXPIRED"
    INCONCLUSIVE = "INCONCLUSIVE"


class DateType(str, Enum):
    EXPIRY_DATE = "EXPIRY_DATE"
    USE_BY_DATE = "USE_BY_DATE"
    BEST_BEFORE_DATE = "BEST_BEFORE_DATE"
    BEST_BEFORE_DURATION = "BEST_BEFORE_DURATION"
    MFG_DATE = "MFG_DATE"
    UNKNOWN = "UNKNOWN"


class ExpiryAssessmentResult(BaseModel):
    state: str = Field(..., description="EXPIRED, NOT_EXPIRED, or INCONCLUSIVE")
    date_type: Optional[str] = Field(None, description="Type of date declaration detected")
    extracted_text: Optional[str] = Field(None, description="Raw date text extracted from package OCR")
    parsed_date: Optional[str] = Field(None, description="Parsed date in ISO format (YYYY-MM-DD or YYYY-MM)")
    mfg_date: Optional[str] = Field(None, description="Manufacturing date in ISO format, if detected")
    best_before_duration: Optional[str] = Field(None, description="Best-before duration text, if detected")
    explanation: str = Field(..., description="Objective explanation and safety context")
    confidence: float = Field(0.0, description="Evidence quality / detection confidence (0.0 to 1.0)")
    reference_date: Optional[str] = Field(None, description="Reference date used for comparison (YYYY-MM-DD)")

    def __getitem__(self, item: str):
        return getattr(self, item)

    def get(self, item: str, default=None):
        return getattr(self, item, default)


class VerificationStatus(str, Enum):
    VERIFIED_RECORD = "VERIFIED_RECORD"
    RECALLED_BATCH = "RECALLED_BATCH"
    UNKNOWN_CODE = "UNKNOWN_CODE"
    INCOMPLETE_RECORD = "INCOMPLETE_RECORD"


class RecallStatus(str, Enum):
    RECALLED_BATCH = "RECALLED_BATCH"
    NO_MATCHING_RECALL = "NO_MATCHING_RECALL"
    UNKNOWN = "UNKNOWN"
    INCONCLUSIVE = "INCONCLUSIVE"


class ProductRecord(BaseModel):
    product_id: str
    name: str
    brand: str
    category: str
    manufacturer: Optional[str] = None
    ingredients: list[str] = Field(default_factory=list)
    declared_allergens: list[str] = Field(default_factory=list)
    data_source: str = "SIMULATED_DEMO_DATA"
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class BatchRecord(BaseModel):
    batch_id: str
    product_id: str
    batch_number: str
    manufacturing_date: Optional[str] = None
    expiry_declaration: Optional[str] = None
    recall_status: str = "NO_MATCHING_RECALL"
    recall_reason: Optional[str] = None
    qr_identifier: str
    data_source: str = "SIMULATED_DEMO_DATA"
    created_at: Optional[str] = None


class RecallInfo(BaseModel):
    status: str
    reason: Optional[str] = None
    data_source: str = "SIMULATED_DEMO_DATA"


class ProductVerificationResponse(BaseModel):
    verification_status: str
    product: Optional[ProductRecord] = None
    batch: Optional[BatchRecord] = None
    expiry_assessment: Optional[ExpiryAssessmentResult] = None
    recall: RecallInfo
    data_source: str = "SIMULATED_DEMO_DATA"
    verified_at: str
    limitations: list[str] = Field(
        default_factory=lambda: [
            "FoodSure 360 verifies records available in its registry.",
            "A matching record does not independently establish that a physical package is genuine or untampered with.",
            "Record verification and expiry assessment do not guarantee food safety.",
            "Declared allergens and date information may be incomplete.",
        ]
    )


class ComplaintCreateRequest(BaseModel):
    product_id: Optional[str] = None
    batch_id: Optional[str] = None
    qr_identifier: Optional[str] = None
    category: str = Field("QUALITY_ISSUE", description="Complaint category")
    description: str = Field(..., description="Description of the issue or concern")
    consumer_contact: Optional[str] = None


class ComplaintResponse(BaseModel):
    status: str = "RECORDED_FUTURE_INTEGRATION"
    message: str
    reference_id: Optional[str] = None
    future_integration_notes: list[str]
    submitted_data: dict


class ProductCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=150, description="Product Name")
    brand: str = Field(..., min_length=2, max_length=100, description="Brand Name")
    category: str = Field("PACKAGED_FOOD", description="Product Category")
    manufacturer: Optional[str] = Field(None, description="Manufacturer or packer declaration")
    ingredients: list[str] = Field(default_factory=list, description="List of ingredients")
    declared_allergens: list[str] = Field(default_factory=list, description="List of declared allergens")
    data_source: Optional[str] = Field("MANUFACTURER_PORTAL", description="Data provenance label")


class BatchCreateRequest(BaseModel):
    product_id: str = Field(..., description="Associated internal Product ID")
    batch_number: str = Field(..., min_length=2, max_length=100, description="Human-readable batch or lot number")
    manufacturing_date: Optional[str] = Field(None, description="Manufacturing or packaging date (YYYY-MM-DD or MM/YYYY)")
    expiry_declaration: Optional[str] = Field(None, description="Expiry or best-before declaration text")
    notes: Optional[str] = Field(None, description="Optional batch notes")


class RegistryStatsResponse(BaseModel):
    total_products: int
    total_batches: int
    total_qr_codes: int
    incomplete_batches: int
    recalled_batches: int


class SessionSaveRequest(BaseModel):
    corrected_declarations: Optional[dict] = Field(default_factory=dict, description="User-edited declaration values")
    declaration_statuses: Optional[dict] = Field(default_factory=dict, description="Status per field, e.g. MANUALLY_CORRECTED")
    product_identifier: Optional[str] = Field(None, description="Product Name or SKU")
    batch_number: Optional[str] = Field(None, description="Batch / Lot number")
    notes: Optional[str] = Field(None, description="Inspector / user review notes")

