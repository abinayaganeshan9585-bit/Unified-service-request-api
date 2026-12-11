"""Duplicate detection engine for unified service requests."""

from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.config import settings
from app.models import DuplicateRecord, ServiceRequest
from app.schemas import NormalizedServiceRequest


@dataclass(frozen=True)
class DuplicateCheckResult:
    """Outcome of duplicate analysis for an incoming normalized request."""

    status: str  # "unique" | "duplicate" | "already_imported"
    original_request: Optional[ServiceRequest] = None
    match_reason: Optional[str] = None
    similarity_score: float = 0.0


def compute_issue_similarity(issue_a: str, issue_b: str) -> float:
    """Compute normalized similarity score between two normalized issue strings."""
    if issue_a == issue_b:
        return 1.0

    tokens_a = set(issue_a.split())
    tokens_b = set(issue_b.split())
    if tokens_a and tokens_a == tokens_b:
        return 1.0

    return round(SequenceMatcher(None, issue_a, issue_b).ratio(), 4)


def is_record_already_imported(db: Session, source_crm: str, request_id: str) -> bool:
    """Return True if this exact (source_crm, request_id) has already been processed."""
    exists_in_requests = (
        db.query(ServiceRequest.id)
        .filter(
            ServiceRequest.source_crm == source_crm,
            ServiceRequest.request_id == request_id,
        )
        .first()
        is not None
    )
    if exists_in_requests:
        return True

    exists_in_duplicates = (
        db.query(DuplicateRecord.id)
        .filter(
            DuplicateRecord.duplicate_source_crm == source_crm,
            DuplicateRecord.duplicate_request_id == request_id,
        )
        .first()
        is not None
    )
    return exists_in_duplicates


def detect_duplicate(
    db: Session,
    candidate: NormalizedServiceRequest,
    similarity_threshold: Optional[float] = None,
) -> DuplicateCheckResult:
    """
    Evaluate whether an incoming normalized service request is:
    1. Already imported (exact same source_crm + request_id),
    2. A duplicate of an existing service request (same email or customer name AND matching issue), or
    3. A unique service request (including distinct issues from an existing customer).
    """
    if is_record_already_imported(db, candidate.source_crm, candidate.request_id):
        return DuplicateCheckResult(status="already_imported")

    threshold = (
        similarity_threshold
        if similarity_threshold is not None
        else settings.duplicate_similarity_threshold
    )

    potential_matches = (
        db.query(ServiceRequest)
        .filter(
            or_(
                ServiceRequest.email == candidate.email,
                ServiceRequest.normalized_customer_name == candidate.normalized_customer_name,
            )
        )
        .order_by(ServiceRequest.id.asc())
        .all()
    )

    best_match: Optional[ServiceRequest] = None
    best_score = 0.0
    best_reason: Optional[str] = None

    for existing in potential_matches:
        similarity = compute_issue_similarity(
            existing.normalized_issue,
            candidate.normalized_issue,
        )
        if similarity < threshold:
            continue

        email_matches = existing.email == candidate.email
        name_matches = existing.normalized_customer_name == candidate.normalized_customer_name

        if email_matches and similarity == 1.0:
            reason = "Matching email and identical normalized issue"
        elif email_matches:
            reason = f"Matching email and similar issue description (score={similarity:.2f})"
        elif name_matches and similarity == 1.0:
            reason = "Matching customer name and identical normalized issue"
        else:
            reason = (
                f"Matching customer name and similar issue description (score={similarity:.2f})"
            )

        # Prefer email match over name-only match when similarity scores tie
        weighted_score = similarity + (0.0001 if email_matches else 0.0)
        best_weighted = best_score + (
            0.0001 if (best_match and best_match.email == candidate.email) else 0.0
        )
        if best_match is None or weighted_score > best_weighted:
            best_match = existing
            best_score = similarity
            best_reason = reason

    if best_match is not None:
        return DuplicateCheckResult(
            status="duplicate",
            original_request=best_match,
            match_reason=best_reason,
            similarity_score=best_score,
        )

    return DuplicateCheckResult(status="unique")

