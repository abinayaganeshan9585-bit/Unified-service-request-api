"""REST API endpoint definitions for the Unified Service Request API."""

from datetime import datetime, timezone
from typing import Any, Optional, Union

from fastapi import APIRouter, Body, Depends, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.schemas import (
    BothImportsPayloadRequest,
    HealthResponse,
    ImportHistoryResponse,
    ImportPayloadRequest,
    MultiSourceImportResponse,
    PaginatedDuplicatesResponse,
    PaginatedServiceRequestsResponse,
    ServiceRequestResponse,
    ServiceRequestUpdate,
    SourceImportResult,
    SummaryResponse,
)
from app.services import (
    generate_summary,
    get_service_request,
    import_all_crms,
    import_crm_dataset,
    list_duplicates,
    list_import_history,
    list_service_requests,
    update_service_request,
)


router = APIRouter()


@router.get("/health", response_model=HealthResponse, tags=["Health"])
def health_check(db: Session = Depends(get_db)) -> Any:
    """Check application and SQLite database connectivity."""
    try:
        db.execute(text("SELECT 1"))
        db_status = "connected"
        http_status = status.HTTP_200_OK
        overall = "healthy"
    except SQLAlchemyError:
        db_status = "disconnected"
        http_status = status.HTTP_503_SERVICE_UNAVAILABLE
        overall = "unhealthy"

    payload = HealthResponse(
        status=overall,
        database=db_status,
        service=settings.app_name,
        version=settings.app_version,
        timestamp=datetime.now(timezone.utc),
    )
    return JSONResponse(status_code=http_status, content=payload.model_dump(mode="json"))


@router.post(
    "/crm/import",
    response_model=MultiSourceImportResponse,
    status_code=status.HTTP_200_OK,
    tags=["CRM Import"],
)
def import_both_crms(
    payload: Optional[BothImportsPayloadRequest] = Body(default=None),
    db: Session = Depends(get_db),
) -> MultiSourceImportResponse:
    """
    Import customer service requests from both CRM1 and CRM2.

    If no JSON body is sent, records are read from `mock_data/crm1.json` and
    `mock_data/crm2.json`. Optionally accepts `{"crm1": [...], "crm2": [...]}`.
    """
    if payload is None:
        return import_all_crms(db)

    return import_all_crms(
        db,
        crm1_records=payload.crm1,
        crm2_records=payload.crm2,
    )


@router.post(
    "/crm/import/{source}",
    response_model=SourceImportResult,
    status_code=status.HTTP_200_OK,
    tags=["CRM Import"],
)
def import_single_crm(
    source: str,
    payload: Optional[Union[ImportPayloadRequest, list[dict[str, Any]]]] = Body(default=None),
    db: Session = Depends(get_db),
) -> SourceImportResult:
    """
    Import customer service requests from a specific CRM (`CRM1` or `CRM2`).

    If no JSON body is provided, reads from the configured mock JSON file.
    Optionally accepts either a JSON array `[...]` or `{"records": [...]}`.
    """
    if payload is None:
        return import_crm_dataset(db, source)

    records = payload if isinstance(payload, list) else payload.records
    return import_crm_dataset(db, source, raw_records=records)


@router.get(
    "/requests",
    response_model=PaginatedServiceRequestsResponse,
    tags=["Service Requests"],
)
def get_requests(
    page: int = Query(default=1, ge=1, description="Page number (1-indexed)"),
    page_size: int = Query(
        default=settings.default_page_size,
        ge=1,
        le=settings.max_page_size,
        description="Number of items per page",
    ),
    source_crm: Optional[str] = Query(default=None, description="Filter by CRM source (CRM1 or CRM2)"),
    status_filter: Optional[str] = Query(
        default=None,
        alias="status",
        description="Filter by standardized status (Open, Closed, Pending)",
    ),
    issue_category: Optional[str] = Query(default=None, description="Filter by issue category"),
    email: Optional[str] = Query(default=None, description="Filter by exact customer email"),
    search: Optional[str] = Query(
        default=None,
        description="Case-insensitive search across request ID, customer name, email, and issue",
    ),
    sort_by: str = Query(default="id", description="Field to sort by"),
    sort_order: str = Query(default="asc", description="Sort direction: asc or desc"),
    db: Session = Depends(get_db),
) -> PaginatedServiceRequestsResponse:
    """Retrieve unified service requests with pagination, filtering, and sorting."""
    return list_service_requests(
        db=db,
        page=page,
        page_size=page_size,
        source_crm=source_crm,
        status=status_filter,
        issue_category=issue_category,
        email=email,
        search=search,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@router.get(
    "/requests/{request_id}",
    response_model=ServiceRequestResponse,
    tags=["Service Requests"],
)
def get_request_by_id(
    request_id: str,
    source_crm: Optional[str] = Query(
        default=None,
        description="Optional CRM source disambiguator if multiple CRMs share an ID",
    ),
    db: Session = Depends(get_db),
) -> ServiceRequestResponse:
    """Retrieve an individual unified service request by external request ID."""
    return get_service_request(db=db, request_id=request_id, source_crm=source_crm)


@router.patch(
    "/requests/{request_id}",
    response_model=ServiceRequestResponse,
    tags=["Service Requests"],
)
def patch_request_by_id(
    request_id: str,
    payload: ServiceRequestUpdate = Body(...),
    source_crm: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
) -> ServiceRequestResponse:
    """Update status or issue description for an existing unified service request."""
    return update_service_request(
        db=db,
        request_id=request_id,
        payload=payload,
        source_crm=source_crm,
    )


@router.get(
    "/duplicates",
    response_model=PaginatedDuplicatesResponse,
    tags=["Duplicates"],
)
def get_duplicates(
    page: int = Query(default=1, ge=1, description="Page number (1-indexed)"),
    page_size: int = Query(
        default=settings.default_page_size,
        ge=1,
        le=settings.max_page_size,
        description="Number of items per page",
    ),
    duplicate_source_crm: Optional[str] = Query(
        default=None, description="Filter by duplicate record's CRM source"
    ),
    original_source_crm: Optional[str] = Query(
        default=None, description="Filter by canonical record's CRM source"
    ),
    db: Session = Depends(get_db),
) -> PaginatedDuplicatesResponse:
    """Retrieve detected duplicate service requests and references to canonical records."""
    return list_duplicates(
        db=db,
        page=page,
        page_size=page_size,
        duplicate_source_crm=duplicate_source_crm,
        original_source_crm=original_source_crm,
    )


@router.get(
    "/summary",
    response_model=SummaryResponse,
    tags=["Summary"],
)
def get_summary(
    source_crm: Optional[str] = Query(
        default=None,
        description="Optional CRM source filter (e.g. CRM1 or CRM2)",
    ),
    db: Session = Depends(get_db),
) -> SummaryResponse:
    """Generate real-time service request summary metrics from SQLite."""
    return generate_summary(db=db, source_crm=source_crm)


@router.get(
    "/imports",
    response_model=list[ImportHistoryResponse],
    tags=["CRM Import"],
)
def get_import_history(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[ImportHistoryResponse]:
    """Retrieve audit history of CRM import runs."""
    return list_import_history(db=db, limit=limit)
