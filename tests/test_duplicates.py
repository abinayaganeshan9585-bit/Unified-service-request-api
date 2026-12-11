"""Unit and database tests for duplicate detection logic."""

from sqlalchemy.orm import Session

from app.duplicate import detect_duplicate
from app.models import DuplicateRecord, ServiceRequest
from app.normalizer import normalize_crm_record
from app.services import import_crm_dataset


def test_cross_crm_duplicate_by_email_and_issue(db_session: Session) -> None:
    first = normalize_crm_record(
        {
            "ticket_id": "A101",
            "customer_name": "Arun",
            "email": "arun@gmail.com",
            "issue": "Network problem",
            "status": "Open",
        },
        "CRM1",
    )
    db_session.add(
        ServiceRequest(
            request_id=first.request_id,
            source_crm=first.source_crm,
            customer_name=first.customer_name,
            email=first.email,
            issue_description=first.issue_description,
            issue_category=first.issue_category,
            normalized_issue=first.normalized_issue,
            normalized_customer_name=first.normalized_customer_name,
            status=first.status,
            raw_payload=first.raw_payload,
        )
    )
    db_session.flush()

    incoming_crm2 = normalize_crm_record(
        {
            "case_no": "B201",
            "client": "Arun",
            "email_address": "ARUN@GMAIL.COM",
            "description": "  Network   problem! ",
            "case_status": "Open",
        },
        "CRM2",
    )
    result = detect_duplicate(db_session, incoming_crm2)

    assert result.status == "duplicate"
    assert result.original_request is not None
    assert result.original_request.request_id == "A101"
    assert result.similarity_score == 1.0


def test_duplicate_by_customer_name_with_different_email(db_session: Session) -> None:
    result_crm1 = import_crm_dataset(
        db_session,
        "CRM1",
        raw_records=[
            {
                "ticket_id": "A108",
                "customer_name": "Karthik Subramanian",
                "email": "karthik.s@gmail.com",
                "issue": "Laptop battery drains within 30 minutes",
                "status": "Open",
            }
        ],
    )
    assert result_crm1.inserted_count == 1

    result_crm2 = import_crm_dataset(
        db_session,
        "CRM2",
        raw_records=[
            {
                "case_no": "B216",
                "client": "  karthik  subramanian ",
                "email_address": "karthik.work@gmail.com",
                "description": "Laptop battery drains within 30 minutes",
                "case_status": "Open",
            }
        ],
    )
    assert result_crm2.inserted_count == 0
    assert result_crm2.duplicate_count == 1

    dup = db_session.query(DuplicateRecord).one()
    assert dup.original_request_id == "A108"
    assert dup.duplicate_request_id == "B216"


def test_same_customer_different_issue_is_not_duplicate(db_session: Session) -> None:
    res = import_crm_dataset(
        db_session,
        "CRM1",
        raw_records=[
            {
                "ticket_id": "A101",
                "customer_name": "Arun",
                "email": "arun@gmail.com",
                "issue": "Network problem",
                "status": "Open",
            },
            {
                "ticket_id": "A112",
                "customer_name": "Arun",
                "email": "arun@gmail.com",
                "issue": "Monthly billing invoice shows wrong tax amount",
                "status": "Pending",
            },
        ],
    )

    assert res.inserted_count == 2
    assert res.duplicate_count == 0
    assert db_session.query(ServiceRequest).count() == 2


def test_repeated_import_is_idempotent(db_session: Session) -> None:
    payload = [
        {
            "ticket_id": "A101",
            "customer_name": "Arun",
            "email": "arun@gmail.com",
            "issue": "Network problem",
            "status": "Open",
        },
        {
            "ticket_id": "A115",
            "customer_name": "Arun",
            "email": "arun@gmail.com",
            "issue": "Network problem!",
            "status": "Open",
        },
    ]

    first_run = import_crm_dataset(db_session, "CRM1", raw_records=payload)
    assert first_run.inserted_count == 1
    assert first_run.duplicate_count == 1
    assert first_run.already_imported_count == 0

    second_run = import_crm_dataset(db_session, "CRM1", raw_records=payload)
    assert second_run.inserted_count == 0
    assert second_run.duplicate_count == 0
    assert second_run.already_imported_count == 2
    assert db_session.query(ServiceRequest).count() == 1
    assert db_session.query(DuplicateRecord).count() == 1

