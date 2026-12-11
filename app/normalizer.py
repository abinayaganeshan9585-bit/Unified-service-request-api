"""Data normalization module for transforming heterogeneous CRM payloads."""

import json
import re
from typing import Any

from app.config import SUPPORTED_CRMS
from app.schemas import NormalizedServiceRequest


class NormalizationError(ValueError):
    """Raised when a CRM record fails validation or cannot be normalized."""


CRM_FIELD_MAPPINGS: dict[str, dict[str, str]] = {
    "CRM1": {
        "request_id": "ticket_id",
        "customer_name": "customer_name",
        "email": "email",
        "issue_description": "issue",
        "status": "status",
    },
    "CRM2": {
        "request_id": "case_no",
        "customer_name": "client",
        "email": "email_address",
        "issue_description": "description",
        "status": "case_status",
    },
}

STATUS_ALIASES: dict[str, str] = {
    "open": "Open",
    "new": "Open",
    "reopened": "Open",
    "closed": "Closed",
    "resolved": "Closed",
    "done": "Closed",
    "completed": "Closed",
    "pending": "Pending",
    "in progress": "Pending",
    "in-progress": "Pending",
    "waiting": "Pending",
    "on hold": "Pending",
}

CATEGORY_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "Security",
        (
            "phishing",
            "suspicious",
            "breach",
            "security",
            "malware",
            "unauthorized",
            "compromised",
        ),
    ),
    (
        "Network",
        (
            "network",
            "wifi",
            "wi fi",
            "internet",
            "vpn",
            "router",
            "dns",
            "connectivity",
            "connection",
            "bandwidth",
            "firewall",
            "ethernet",
        ),
    ),
    (
        "Billing",
        (
            "billing",
            "invoice",
            "payment",
            "refund",
            "charge",
            "overcharged",
            "subscription",
            "receipt",
            "card",
        ),
    ),
    (
        "Account & Access",
        (
            "login",
            "log in",
            "password",
            "account",
            "locked",
            "2fa",
            "mfa",
            "sso",
            "permission",
            "access",
            "authentication",
            "signup",
        ),
    ),
    (
        "Hardware",
        (
            "laptop",
            "printer",
            "monitor",
            "keyboard",
            "hardware",
            "device",
            "battery",
            "screen",
            "headset",
            "dock",
        ),
    ),
    (
        "Performance",
        (
            "slow",
            "performance",
            "timeout",
            "lag",
            "unresponsive",
            "latency",
        ),
    ),
    (
        "Software & Bug",
        (
            "crash",
            "error",
            "bug",
            "install",
            "update",
            "software",
            "app",
            "application",
            "freeze",
            "sync",
            "export",
            "dashboard",
            "report",
        ),
    ),
)

EMAIL_REGEX = re.compile(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$")
NON_ALNUM_REGEX = re.compile(r"[^a-z0-9\s]+")


def normalize_source_name(source_crm: str) -> str:
    """Validate and standardize the CRM source identifier (CRM1 or CRM2)."""
    if not isinstance(source_crm, str):
        raise NormalizationError("CRM source must be a string.")
    cleaned = source_crm.strip().upper()
    if cleaned not in SUPPORTED_CRMS:
        raise NormalizationError(
            f"Unsupported CRM source '{source_crm}'. Supported sources: {', '.join(SUPPORTED_CRMS)}."
        )
    return cleaned


def clean_whitespace(value: str) -> str:
    """Trim leading/trailing whitespace and collapse internal whitespace runs."""
    return " ".join(value.split())


def normalize_text_for_matching(text: str) -> str:
    """Lowercase text, strip punctuation, and collapse whitespace for duplicate comparison."""
    lowered = text.lower()
    alnum_only = NON_ALNUM_REGEX.sub(" ", lowered)
    return clean_whitespace(alnum_only)


def normalize_email(raw_email: Any) -> str:
    """Standardize and validate an email address."""
    if not isinstance(raw_email, str):
        raise NormalizationError("Field 'email' must be a valid string.")
    cleaned = clean_whitespace(raw_email).lower()
    if not cleaned:
        raise NormalizationError("Field 'email' is required and cannot be empty.")
    if not EMAIL_REGEX.match(cleaned):
        raise NormalizationError(f"Invalid email format: '{raw_email}'.")
    return cleaned


def normalize_status(raw_status: Any) -> str:
    """Standardize status variants to Open, Closed, or Pending."""
    if not isinstance(raw_status, str):
        raise NormalizationError("Field 'status' must be a valid string.")
    cleaned = clean_whitespace(raw_status).lower()
    if not cleaned:
        raise NormalizationError("Field 'status' is required and cannot be empty.")
    standardized = STATUS_ALIASES.get(cleaned)
    if standardized is None:
        raise NormalizationError(
            f"Invalid status '{raw_status}'. Expected one of: Open, Closed, Pending."
        )
    return standardized


def categorize_issue(issue_description: str) -> str:
    """Assign a service request category based on normalized issue keywords."""
    normalized = normalize_text_for_matching(issue_description)
    padded = f" {normalized} "
    for category, keywords in CATEGORY_KEYWORDS:
        for keyword in keywords:
            if f" {keyword} " in padded or keyword in normalized:
                return category
    return "General"


def _extract_required_string(record: dict[str, Any], source_field: str, target_field: str) -> str:
    """Extract and clean a required string field from a raw CRM dictionary."""
    if source_field not in record:
        raise NormalizationError(
            f"Missing required field '{source_field}' (mapped to '{target_field}')."
        )
    value = record[source_field]
    if not isinstance(value, str):
        raise NormalizationError(
            f"Field '{source_field}' must be a non-empty string."
        )
    cleaned = clean_whitespace(value)
    if not cleaned:
        raise NormalizationError(
            f"Field '{source_field}' is required and cannot be blank."
        )
    return cleaned


def normalize_crm_record(raw_record: Any, source_crm: str) -> NormalizedServiceRequest:
    """Transform a raw CRM1 or CRM2 dictionary into the unified normalized schema."""
    source = normalize_source_name(source_crm)
    if not isinstance(raw_record, dict):
        raise NormalizationError("Each CRM record must be a JSON object.")

    mapping = CRM_FIELD_MAPPINGS[source]

    request_id = _extract_required_string(raw_record, mapping["request_id"], "request_id")
    customer_name = _extract_required_string(
        raw_record, mapping["customer_name"], "customer_name"
    )
    issue_description = _extract_required_string(
        raw_record, mapping["issue_description"], "issue_description"
    )

    email_field = mapping["email"]
    if email_field not in raw_record:
        raise NormalizationError(f"Missing required field '{email_field}' (mapped to 'email').")
    email = normalize_email(raw_record[email_field])

    status_field = mapping["status"]
    if status_field not in raw_record:
        raise NormalizationError(f"Missing required field '{status_field}' (mapped to 'status').")
    status = normalize_status(raw_record[status_field])

    return NormalizedServiceRequest(
        request_id=request_id,
        source_crm=source,  # type: ignore[arg-type]
        customer_name=customer_name,
        email=email,
        issue_description=issue_description,
        status=status,  # type: ignore[arg-type]
        issue_category=categorize_issue(issue_description),
        normalized_issue=normalize_text_for_matching(issue_description),
        normalized_customer_name=normalize_text_for_matching(customer_name),
        raw_payload=json.dumps(raw_record, ensure_ascii=False, sort_keys=True),
    )
