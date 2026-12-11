"""Unit tests for the CRM data normalization module."""

import json

import pytest

from app.normalizer import (
    NormalizationError,
    categorize_issue,
    normalize_crm_record,
    normalize_email,
    normalize_source_name,
    normalize_status,
    normalize_text_for_matching,
)


def test_normalize_crm1_record_success() -> None:
    raw = {
        "ticket_id": "  A101  ",
        "customer_name": "  Arun   Kumar ",
        "email": "  ARUN.KUMAR@GMAIL.COM ",
        "issue": "  Network   problem  ",
        "status": " open ",
        "priority": "High",
    }

    normalized = normalize_crm_record(raw, "crm1")

    assert normalized.request_id == "A101"
    assert normalized.source_crm == "CRM1"
    assert normalized.customer_name == "Arun Kumar"
    assert normalized.email == "arun.kumar@gmail.com"
    assert normalized.issue_description == "Network problem"
    assert normalized.status == "Open"
    assert normalized.issue_category == "Network"
    assert normalized.normalized_issue == "network problem"
    assert normalized.normalized_customer_name == "arun kumar"
    assert json.loads(normalized.raw_payload)["ticket_id"] == "  A101  "


def test_normalize_crm2_record_success() -> None:
    raw = {
        "case_no": "B201",
        "client": "Priya Nair",
        "email_address": "Priya.Nair@Outlook.COM",
        "description": "Double charge on monthly invoice",
        "case_status": "in progress",
    }

    normalized = normalize_crm_record(raw, "CRM2")

    assert normalized.request_id == "B201"
    assert normalized.source_crm == "CRM2"
    assert normalized.customer_name == "Priya Nair"
    assert normalized.email == "priya.nair@outlook.com"
    assert normalized.issue_description == "Double charge on monthly invoice"
    assert normalized.status == "Pending"
    assert normalized.issue_category == "Billing"


@pytest.mark.parametrize(
    ("raw_status", "expected"),
    [
        ("Open", "Open"),
        ("  NEW ", "Open"),
        ("resolved", "Closed"),
        ("CLOSED", "Closed"),
        ("In Progress", "Pending"),
        ("waiting", "Pending"),
    ],
)
def test_normalize_status_variants(raw_status: str, expected: str) -> None:
    assert normalize_status(raw_status) == expected


def test_normalize_status_invalid_raises() -> None:
    with pytest.raises(NormalizationError, match="Invalid status"):
        normalize_status("Escalated")


@pytest.mark.parametrize(
    "bad_email",
    ["", "   ", "not-an-email", "missing@domain", "@example.com"],
)
def test_normalize_email_invalid_raises(bad_email: str) -> None:
    with pytest.raises(NormalizationError):
        normalize_email(bad_email)


def test_normalize_crm_record_missing_required_field_raises() -> None:
    incomplete_crm1 = {
        "ticket_id": "A999",
        "customer_name": "Test User",
        "email": "test@example.com",
        "status": "Open",
    }
    with pytest.raises(NormalizationError, match="issue"):
        normalize_crm_record(incomplete_crm1, "CRM1")


def test_normalize_crm_record_invalid_source_raises() -> None:
    with pytest.raises(NormalizationError, match="Unsupported CRM source"):
        normalize_source_name("CRM99")


def test_normalize_crm_record_non_dict_raises() -> None:
    with pytest.raises(NormalizationError, match="JSON object"):
        normalize_crm_record(["not", "a", "dict"], "CRM1")


def test_text_normalization_and_categorization() -> None:
    assert normalize_text_for_matching("  VPN   connection drops! ") == "vpn connection drops"
    assert categorize_issue("Suspicious login alert") == "Security"
    assert categorize_issue("Laptop battery drains quickly") == "Hardware"

