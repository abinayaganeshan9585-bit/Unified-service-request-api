"""Pydantic schemas for API requests, responses, and normalized payloads."""

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class NormalizedServiceRequest(BaseModel):
    """Canonical representation produced from any supported CRM payload."""

    request_id: str
    source_crm: Literal["CRM1", "CRM2"]
    customer_name: str
    email: str
    issue_description: str
    status: Literal["Open", "Closed", "Pending"]
    issue_category: str
    normalized_issue: str
    normalized_customer_name: str
    raw_payload: str


class ServiceRequestResponse(BaseModel):
    """Public representation of a stored unified service request."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    request_id: str
    source_crm: str
    customer_name: str
    email: str
    issue_description: str
    issue_category: str
    status: str
    created_at: datetime
    updated_at: datetime


class ServiceRequestUpdate(BaseModel):
    """Fields allowed when updating an existing service request."""

    status: Optional[str] = Field(default=None, description="New status (Open, Closed, Pending)")
    issue_description: Optional[str] = Field(default=None, min_length=3, max_length=2000)


class PaginatedServiceRequestsResponse(BaseModel):
    """Paginated list of service requests."""

    total: int
    page: int
    page_size: int
    total_pages: int
    items: list[ServiceRequestResponse]


class DuplicateRecordResponse(BaseModel):
    """Public representation of a detected duplicate record."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    original_service_request_id: int
    original_request_id: str
    original_source_crm: str
    duplicate_request_id: str
    duplicate_source_crm: str
    customer_name: str
    email: str
    issue_description: str
    status: str
    match_reason: str
    similarity_score: float
    detected_at: datetime


class PaginatedDuplicatesResponse(BaseModel):
    """Paginated list of duplicate records."""

    total: int
    page: int
    page_size: int
    total_pages: int
    items: list[DuplicateRecordResponse]


class InvalidRecordDetail(BaseModel):
    """Details describing why an incoming CRM record failed validation."""

    index: int
    source_crm: str
    record_id: Optional[str] = None
    error: str


class SourceImportResult(BaseModel):
    """Outcome summary for importing one CRM source."""

    source_crm: str
    import_history_id: int
    total_processed: int
    inserted_count: int
    duplicate_count: int
    already_imported_count: int
    invalid_count: int
    status: str
    invalid_records: list[InvalidRecordDetail] = Field(default_factory=list)


class MultiSourceImportResponse(BaseModel):
    """Aggregated outcome summary when importing from both CRM1 and CRM2."""

    message: str
    total_processed: int
    total_inserted: int
    total_duplicates: int
    total_already_imported: int
    total_invalid: int
    sources: list[SourceImportResult]


class ImportPayloadRequest(BaseModel):
    """Optional JSON body for custom single-CRM imports."""

    records: list[dict[str, Any]] = Field(..., min_length=1)


class BothImportsPayloadRequest(BaseModel):
    """Optional JSON body for custom multi-CRM imports."""

    crm1: Optional[list[dict[str, Any]]] = None
    crm2: Optional[list[dict[str, Any]]] = None


class ImportHistoryResponse(BaseModel):
    """Public representation of an import audit log entry."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    source_crm: str
    total_processed: int
    inserted_count: int
    duplicate_count: int
    already_imported_count: int
    invalid_count: int
    status: str
    error_details: Optional[str] = None
    imported_at: datetime


class SummaryResponse(BaseModel):
    """Service request summary calculated dynamically from SQLite."""

    source_crm_filter: Optional[str] = None
    total_imported_records: int
    total_unique_requests: int
    total_duplicate_records: int
    open_requests: int
    closed_requests: int
    pending_requests: int
    requests_by_crm_source: dict[str, int]
    requests_by_issue_category: dict[str, int]


class HealthResponse(BaseModel):
    """Application and database health check payload."""

    status: str
    database: str
    service: str
    version: str
    timestamp: datetime


class ErrorResponse(BaseModel):
    """Standardized API error payload."""

    error: str
    detail: Any = None
