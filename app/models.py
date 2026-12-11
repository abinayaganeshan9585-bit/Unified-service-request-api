"""SQLAlchemy ORM models for service requests, duplicates, and import history."""

from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.database import Base


def _utc_now() -> datetime:
    """Return current UTC timestamp."""
    return datetime.now(timezone.utc)


class ServiceRequest(Base):
    """Unified, deduplicated customer service request stored in SQLite."""

    __tablename__ = "service_requests"
    __table_args__ = (
        UniqueConstraint("source_crm", "request_id", name="uq_source_request_id"),
        CheckConstraint("status IN ('Open', 'Closed', 'Pending')", name="ck_service_request_status"),
        CheckConstraint("source_crm IN ('CRM1', 'CRM2')", name="ck_service_request_source"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    request_id = Column(String(64), nullable=False, index=True)
    source_crm = Column(String(20), nullable=False, index=True)
    customer_name = Column(String(150), nullable=False)
    email = Column(String(254), nullable=False, index=True)
    issue_description = Column(Text, nullable=False)
    issue_category = Column(String(100), nullable=False, index=True)
    normalized_issue = Column(Text, nullable=False, index=True)
    normalized_customer_name = Column(String(150), nullable=False, index=True)
    status = Column(String(20), nullable=False, index=True)
    raw_payload = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        onupdate=_utc_now,
    )

    duplicates = relationship(
        "DuplicateRecord",
        back_populates="original_request",
        cascade="all, delete-orphan",
    )


class ImportHistory(Base):
    """Audit log of every CRM import execution."""

    __tablename__ = "import_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    source_crm = Column(String(20), nullable=False, index=True)
    total_processed = Column(Integer, nullable=False, default=0)
    inserted_count = Column(Integer, nullable=False, default=0)
    duplicate_count = Column(Integer, nullable=False, default=0)
    already_imported_count = Column(Integer, nullable=False, default=0)
    invalid_count = Column(Integer, nullable=False, default=0)
    status = Column(String(20), nullable=False)
    error_details = Column(Text, nullable=True)
    imported_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)

    duplicate_records = relationship("DuplicateRecord", back_populates="import_run")


class DuplicateRecord(Base):
    """Detected duplicate service request linking back to the canonical record."""

    __tablename__ = "duplicate_records"
    __table_args__ = (
        UniqueConstraint(
            "duplicate_source_crm",
            "duplicate_request_id",
            name="uq_duplicate_source_request_id",
        ),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    original_service_request_id = Column(
        Integer,
        ForeignKey("service_requests.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    original_request_id = Column(String(64), nullable=False, index=True)
    original_source_crm = Column(String(20), nullable=False)
    duplicate_request_id = Column(String(64), nullable=False, index=True)
    duplicate_source_crm = Column(String(20), nullable=False, index=True)
    customer_name = Column(String(150), nullable=False)
    email = Column(String(254), nullable=False)
    issue_description = Column(Text, nullable=False)
    status = Column(String(20), nullable=False)
    match_reason = Column(String(255), nullable=False)
    similarity_score = Column(Float, nullable=False)
    raw_payload = Column(Text, nullable=False)
    import_history_id = Column(
        Integer,
        ForeignKey("import_history.id", ondelete="SET NULL"),
        nullable=True,
    )
    detected_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)

    original_request = relationship("ServiceRequest", back_populates="duplicates")
    import_run = relationship("ImportHistory", back_populates="duplicate_records")

