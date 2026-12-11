"""Business logic and SQLite service operations."""

import json
import math
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import func, or_
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import settings
from app.duplicate import detect_duplicate
from app.models import DuplicateRecord, ImportHistory, ServiceRequest
from app.normalizer import (
    NormalizationError,
    categorize_issue,
    clean_whitespace,
    normalize_crm_record,
    normalize_source_name,
    normalize_status,
    normalize_text_for_matching,
)
from app.schemas import (
    DuplicateRecordResponse,
    ImportHistoryResponse,
    InvalidRecordDetail,
    MultiSourceImportResponse,
    PaginatedDuplicatesResponse,
    PaginatedServiceRequestsResponse,
    ServiceRequestResponse,
    ServiceRequestUpdate,
    SourceImportResult,
    SummaryResponse,
)


class AppServiceError(Exception):
    """Base application error carrying a safe HTTP status code and message."""

    def __init__(self, message: str, status_code: int = 400, detail: Any = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.detail = detail


class InvalidSourceError(AppServiceError):
    """Raised when an unsupported CRM source name is supplied."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=400)


class MalformedJSONError(AppServiceError):
    """Raised when a CRM data file or payload contains invalid JSON."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=400)


class ResourceNotFoundError(AppServiceError):
    """Raised when a requested record does not exist."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=404)


class ValidationFailedError(AppServiceError):
    """Raised when query parameters or update payloads fail business validation."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=422)


class DatabaseOperationError(AppServiceError):
    """Raised when an unexpected database failure occurs."""

    def __init__(self, message: str = "A database error occurred while processing the request.") -> None:
        super().__init__(message, status_code=500)


SORTABLE_REQUEST_COLUMNS = {
    "id": ServiceRequest.id,
    "request_id": ServiceRequest.request_id,
    "source_crm": ServiceRequest.source_crm,
    "customer_name": ServiceRequest.customer_name,
    "status": ServiceRequest.status,
    "issue_category": ServiceRequest.issue_category,
    "created_at": ServiceRequest.created_at,
    "updated_at": ServiceRequest.updated_at,
}


def _get_crm_file_path(source_crm: str) -> Path:
    """Resolve the configured JSON dataset path for a validated CRM source."""
    if source_crm == "CRM1":
        return settings.crm1_file
    if source_crm == "CRM2":
        return settings.crm2_file
    raise InvalidSourceError(f"Unsupported CRM source '{source_crm}'.")


def load_crm_json_file(source_crm: str) -> list[Any]:
    """Read and parse a mock CRM JSON dataset file."""
    source = _validate_source(source_crm)
    file_path = _get_crm_file_path(source)
    if not file_path.exists():
        raise ResourceNotFoundError(f"Mock data file for {source} was not found.")

    try:
        raw_text = file_path.read_text(encoding="utf-8")
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise MalformedJSONError(
            f"Malformed JSON in {source} dataset at line {exc.lineno}, column {exc.colno}."
        ) from exc
    except OSError as exc:
        raise AppServiceError(f"Unable to read {source} dataset file.", status_code=500) from exc

    if not isinstance(parsed, list):
        raise MalformedJSONError(f"Expected a JSON array of records in {source} dataset.")

    return parsed


def _validate_source(source_crm: str) -> str:
    """Validate CRM source name and map NormalizationError to InvalidSourceError."""
    try:
        return normalize_source_name(source_crm)
    except NormalizationError as exc:
        raise InvalidSourceError(str(exc)) from exc


def _extract_raw_record_id(raw_record: Any, source_crm: str) -> Optional[str]:
    """Best-effort extraction of an external record ID for invalid-record reporting."""
    if not isinstance(raw_record, dict):
        return None
    key = "ticket_id" if source_crm == "CRM1" else "case_no"
    val = raw_record.get(key)
    return str(val).strip() if val is not None else None


def import_crm_dataset(
    db: Session,
    source_crm: str,
    raw_records: Optional[list[Any]] = None,
) -> SourceImportResult:
    """Normalize, deduplicate, and persist records for a single CRM source."""
    source = _validate_source(source_crm)
    records = raw_records if raw_records is not None else load_crm_json_file(source)

    import_entry = ImportHistory(
        source_crm=source,
        total_processed=len(records),
        status="SUCCESS",
    )

    inserted_count = 0
    duplicate_count = 0
    already_imported_count = 0
    invalid_records: list[InvalidRecordDetail] = []

    try:
        db.add(import_entry)
        db.flush()

        for index, raw_record in enumerate(records):
            try:
                normalized = normalize_crm_record(raw_record, source)
            except NormalizationError as exc:
                invalid_records.append(
                    InvalidRecordDetail(
                        index=index,
                        source_crm=source,
                        record_id=_extract_raw_record_id(raw_record, source),
                        error=str(exc),
                    )
                )
                continue

            dup_result = detect_duplicate(db, normalized)
            if dup_result.status == "already_imported":
                already_imported_count += 1
                continue

            if dup_result.status == "duplicate" and dup_result.original_request is not None:
                duplicate_entry = DuplicateRecord(
                    original_service_request_id=dup_result.original_request.id,
                    original_request_id=dup_result.original_request.request_id,
                    original_source_crm=dup_result.original_request.source_crm,
                    duplicate_request_id=normalized.request_id,
                    duplicate_source_crm=normalized.source_crm,
                    customer_name=normalized.customer_name,
                    email=normalized.email,
                    issue_description=normalized.issue_description,
                    status=normalized.status,
                    match_reason=dup_result.match_reason or "Matched existing service request",
                    similarity_score=dup_result.similarity_score,
                    raw_payload=normalized.raw_payload,
                    import_history_id=import_entry.id,
                )
                db.add(duplicate_entry)
                db.flush()
                duplicate_count += 1
                continue

            service_request = ServiceRequest(
                request_id=normalized.request_id,
                source_crm=normalized.source_crm,
                customer_name=normalized.customer_name,
                email=normalized.email,
                issue_description=normalized.issue_description,
                issue_category=normalized.issue_category,
                normalized_issue=normalized.normalized_issue,
                normalized_customer_name=normalized.normalized_customer_name,
                status=normalized.status,
                raw_payload=normalized.raw_payload,
            )
            db.add(service_request)
            db.flush()
            inserted_count += 1

        invalid_count = len(invalid_records)
        if invalid_count == 0:
            run_status = "SUCCESS"
        elif inserted_count + duplicate_count + already_imported_count > 0:
            run_status = "PARTIAL"
        else:
            run_status = "FAILED"

        import_entry.inserted_count = inserted_count
        import_entry.duplicate_count = duplicate_count
        import_entry.already_imported_count = already_imported_count
        import_entry.invalid_count = invalid_count
        import_entry.status = run_status
        import_entry.error_details = (
            json.dumps([item.model_dump() for item in invalid_records], ensure_ascii=False)
            if invalid_records
            else None
        )

        db.commit()
        db.refresh(import_entry)
    except SQLAlchemyError as exc:
        db.rollback()
        raise DatabaseOperationError() from exc

    return SourceImportResult(
        source_crm=source,
        import_history_id=import_entry.id,
        total_processed=len(records),
        inserted_count=inserted_count,
        duplicate_count=duplicate_count,
        already_imported_count=already_imported_count,
        invalid_count=len(invalid_records),
        status=import_entry.status,
        invalid_records=invalid_records,
    )


def import_all_crms(
    db: Session,
    crm1_records: Optional[list[Any]] = None,
    crm2_records: Optional[list[Any]] = None,
) -> MultiSourceImportResponse:
    """Import records from both CRM1 and CRM2 sequentially within independent transactions."""
    results = [
        import_crm_dataset(db, "CRM1", raw_records=crm1_records),
        import_crm_dataset(db, "CRM2", raw_records=crm2_records),
    ]

    total_processed = sum(r.total_processed for r in results)
    total_inserted = sum(r.inserted_count for r in results)
    total_duplicates = sum(r.duplicate_count for r in results)
    total_already_imported = sum(r.already_imported_count for r in results)
    total_invalid = sum(r.invalid_count for r in results)

    return MultiSourceImportResponse(
        message="CRM import completed.",
        total_processed=total_processed,
        total_inserted=total_inserted,
        total_duplicates=total_duplicates,
        total_already_imported=total_already_imported,
        total_invalid=total_invalid,
        sources=results,
    )


def list_service_requests(
    db: Session,
    page: int = 1,
    page_size: int = 20,
    source_crm: Optional[str] = None,
    status: Optional[str] = None,
    issue_category: Optional[str] = None,
    email: Optional[str] = None,
    search: Optional[str] = None,
    sort_by: str = "id",
    sort_order: str = "asc",
) -> PaginatedServiceRequestsResponse:
    """Query unified service requests with filtering, sorting, and pagination."""
    if sort_by not in SORTABLE_REQUEST_COLUMNS:
        allowed = ", ".join(SORTABLE_REQUEST_COLUMNS.keys())
        raise ValidationFailedError(f"Invalid sort_by '{sort_by}'. Allowed values: {allowed}.")
    if sort_order.lower() not in {"asc", "desc"}:
        raise ValidationFailedError("Invalid sort_order. Expected 'asc' or 'desc'.")

    query = db.query(ServiceRequest)

    if source_crm:
        validated_source = _validate_source(source_crm)
        query = query.filter(ServiceRequest.source_crm == validated_source)

    if status:
        try:
            validated_status = normalize_status(status)
        except NormalizationError as exc:
            raise ValidationFailedError(str(exc)) from exc
        query = query.filter(ServiceRequest.status == validated_status)

    if issue_category:
        query = query.filter(
            func.lower(ServiceRequest.issue_category) == clean_whitespace(issue_category).lower()
        )

    if email:
        query = query.filter(ServiceRequest.email == clean_whitespace(email).lower())

    if search:
        pattern = f"%{clean_whitespace(search).lower()}%"
        query = query.filter(
            or_(
                func.lower(ServiceRequest.request_id).like(pattern),
                func.lower(ServiceRequest.customer_name).like(pattern),
                func.lower(ServiceRequest.email).like(pattern),
                func.lower(ServiceRequest.issue_description).like(pattern),
            )
        )

    total = query.count()
    sort_column = SORTABLE_REQUEST_COLUMNS[sort_by]
    order_clause = sort_column.desc() if sort_order.lower() == "desc" else sort_column.asc()

    offset = (page - 1) * page_size
    rows = query.order_by(order_clause, ServiceRequest.id.asc()).offset(offset).limit(page_size).all()
    total_pages = math.ceil(total / page_size) if total > 0 else 0

    return PaginatedServiceRequestsResponse(
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        items=[ServiceRequestResponse.model_validate(row) for row in rows],
    )


def get_service_request(
    db: Session,
    request_id: str,
    source_crm: Optional[str] = None,
) -> ServiceRequestResponse:
    """Retrieve a single service request by its external request_id."""
    cleaned_id = clean_whitespace(request_id)
    query = db.query(ServiceRequest).filter(ServiceRequest.request_id == cleaned_id)
    if source_crm:
        query = query.filter(ServiceRequest.source_crm == _validate_source(source_crm))

    record = query.order_by(ServiceRequest.id.asc()).first()
    if record is None:
        raise ResourceNotFoundError(f"Service request '{cleaned_id}' was not found.")

    return ServiceRequestResponse.model_validate(record)


def update_service_request(
    db: Session,
    request_id: str,
    payload: ServiceRequestUpdate,
    source_crm: Optional[str] = None,
) -> ServiceRequestResponse:
    """Update status or issue description of an existing service request."""
    if payload.status is None and payload.issue_description is None:
        raise ValidationFailedError("At least one field ('status' or 'issue_description') must be provided.")

    cleaned_id = clean_whitespace(request_id)
    query = db.query(ServiceRequest).filter(ServiceRequest.request_id == cleaned_id)
    if source_crm:
        query = query.filter(ServiceRequest.source_crm == _validate_source(source_crm))

    record = query.order_by(ServiceRequest.id.asc()).first()
    if record is None:
        raise ResourceNotFoundError(f"Service request '{cleaned_id}' was not found.")

    if payload.status is not None:
        try:
            record.status = normalize_status(payload.status)
        except NormalizationError as exc:
            raise ValidationFailedError(str(exc)) from exc

    if payload.issue_description is not None:
        cleaned_issue = clean_whitespace(payload.issue_description)
        if not cleaned_issue:
            raise ValidationFailedError("Field 'issue_description' cannot be blank.")
        record.issue_description = cleaned_issue
        record.issue_category = categorize_issue(cleaned_issue)
        record.normalized_issue = normalize_text_for_matching(cleaned_issue)

    try:
        db.commit()
        db.refresh(record)
    except SQLAlchemyError as exc:
        db.rollback()
        raise DatabaseOperationError() from exc

    return ServiceRequestResponse.model_validate(record)


def list_duplicates(
    db: Session,
    page: int = 1,
    page_size: int = 20,
    duplicate_source_crm: Optional[str] = None,
    original_source_crm: Optional[str] = None,
) -> PaginatedDuplicatesResponse:
    """Retrieve detected duplicate records with optional CRM source filtering and pagination."""
    query = db.query(DuplicateRecord)

    if duplicate_source_crm:
        query = query.filter(
            DuplicateRecord.duplicate_source_crm == _validate_source(duplicate_source_crm)
        )
    if original_source_crm:
        query = query.filter(
            DuplicateRecord.original_source_crm == _validate_source(original_source_crm)
        )

    total = query.count()
    offset = (page - 1) * page_size
    rows = query.order_by(DuplicateRecord.id.asc()).offset(offset).limit(page_size).all()
    total_pages = math.ceil(total / page_size) if total > 0 else 0

    return PaginatedDuplicatesResponse(
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        items=[DuplicateRecordResponse.model_validate(row) for row in rows],
    )


def list_import_history(db: Session, limit: int = 50) -> list[ImportHistoryResponse]:
    """Retrieve recent CRM import audit records."""
    rows = db.query(ImportHistory).order_by(ImportHistory.id.desc()).limit(limit).all()
    return [ImportHistoryResponse.model_validate(row) for row in rows]


def generate_summary(db: Session, source_crm: Optional[str] = None) -> SummaryResponse:
    """Compute real-time summary metrics directly from SQLite tables."""
    validated_source = _validate_source(source_crm) if source_crm else None

    req_query = db.query(ServiceRequest)
    dup_query = db.query(DuplicateRecord)

    if validated_source:
        req_query = req_query.filter(ServiceRequest.source_crm == validated_source)
        dup_query = dup_query.filter(DuplicateRecord.duplicate_source_crm == validated_source)

    total_unique_requests = req_query.count()
    total_duplicate_records = dup_query.count()
    total_imported_records = total_unique_requests + total_duplicate_records

    status_rows = (
        req_query.with_entities(ServiceRequest.status, func.count(ServiceRequest.id))
        .group_by(ServiceRequest.status)
        .all()
    )
    status_counts = {status_name: count for status_name, count in status_rows}

    crm_rows = (
        req_query.with_entities(ServiceRequest.source_crm, func.count(ServiceRequest.id))
        .group_by(ServiceRequest.source_crm)
        .all()
    )
    requests_by_crm_source = {crm: count for crm, count in crm_rows}

    category_rows = (
        req_query.with_entities(ServiceRequest.issue_category, func.count(ServiceRequest.id))
        .group_by(ServiceRequest.issue_category)
        .order_by(func.count(ServiceRequest.id).desc())
        .all()
    )
    requests_by_issue_category = {category: count for category, count in category_rows}

    return SummaryResponse(
        source_crm_filter=validated_source,
        total_imported_records=total_imported_records,
        total_unique_requests=total_unique_requests,
        total_duplicate_records=total_duplicate_records,
        open_requests=status_counts.get("Open", 0),
        closed_requests=status_counts.get("Closed", 0),
        pending_requests=status_counts.get("Pending", 0),
        requests_by_crm_source=requests_by_crm_source,
        requests_by_issue_category=requests_by_issue_category,
    )

