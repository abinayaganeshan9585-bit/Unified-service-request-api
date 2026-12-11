"""End-to-end API integration tests for all Unified Service Request endpoints."""

from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.config import settings


def test_health_endpoint(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "healthy"
    assert body["database"] == "connected"
    assert body["service"] == settings.app_name


def test_import_crm1_and_crm2_individually(client: TestClient) -> None:
    res1 = client.post("/crm/import/CRM1")
    assert res1.status_code == 200
    body1 = res1.json()
    assert body1["source_crm"] == "CRM1"
    assert body1["total_processed"] == 18
    assert body1["inserted_count"] == 16
    assert body1["duplicate_count"] == 1
    assert body1["invalid_count"] == 1
    assert body1["status"] == "PARTIAL"
    assert len(body1["invalid_records"]) == 1
    assert body1["invalid_records"][0]["record_id"] == "A118"

    res2 = client.post("/crm/import/CRM2")
    assert res2.status_code == 200
    body2 = res2.json()
    assert body2["source_crm"] == "CRM2"
    assert body2["total_processed"] == 18
    assert body2["inserted_count"] == 12
    assert body2["duplicate_count"] == 5
    assert body2["invalid_count"] == 1
    assert body2["status"] == "PARTIAL"
    assert body2["invalid_records"][0]["record_id"] == "B218"


def test_import_both_crms_and_repeat_import(client: TestClient) -> None:
    first = client.post("/crm/import")
    assert first.status_code == 200
    data = first.json()
    assert data["total_processed"] == 36
    assert data["total_inserted"] == 28
    assert data["total_duplicates"] == 6
    assert data["total_invalid"] == 2
    assert data["total_already_imported"] == 0

    second = client.post("/crm/import")
    assert second.status_code == 200
    repeat_data = second.json()
    assert repeat_data["total_inserted"] == 0
    assert repeat_data["total_duplicates"] == 0
    assert repeat_data["total_already_imported"] == 34
    assert repeat_data["total_invalid"] == 2


def test_get_requests_pagination_filtering_sorting(client: TestClient) -> None:
    client.post("/crm/import")

    page1 = client.get("/requests?page=1&page_size=10")
    assert page1.status_code == 200
    p1_data = page1.json()
    assert p1_data["total"] == 28
    assert p1_data["total_pages"] == 3
    assert len(p1_data["items"]) == 10

    crm2_open = client.get("/requests?source_crm=CRM2&status=Open&sort_by=request_id&sort_order=desc")
    assert crm2_open.status_code == 200
    filtered = crm2_open.json()["items"]
    assert len(filtered) > 0
    assert all(item["source_crm"] == "CRM2" and item["status"] == "Open" for item in filtered)
    ids = [item["request_id"] for item in filtered]
    assert ids == sorted(ids, reverse=True)

    arun_requests = client.get("/requests?email=arun@gmail.com")
    assert arun_requests.status_code == 200
    arun_items = arun_requests.json()["items"]
    # A101 (Network), A112 (Billing), B214 (Software & Bug) must stay separate; B201 is duplicate
    assert {item["request_id"] for item in arun_items} == {"A101", "A112", "B214"}


def test_get_and_patch_single_request(client: TestClient) -> None:
    client.post("/crm/import")

    get_res = client.get("/requests/A101")
    assert get_res.status_code == 200
    assert get_res.json()["customer_name"] == "Arun"
    assert get_res.json()["status"] == "Open"

    patch_res = client.patch("/requests/A101", json={"status": "resolved"})
    assert patch_res.status_code == 200
    assert patch_res.json()["status"] == "Closed"

    bad_patch = client.patch("/requests/A101", json={"status": "BadStatus"})
    assert bad_patch.status_code == 422

    missing_res = client.get("/requests/DOES_NOT_EXIST")
    assert missing_res.status_code == 404


def test_get_duplicates_endpoint(client: TestClient) -> None:
    client.post("/crm/import")

    res = client.get("/duplicates")
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 6
    dup_ids = {item["duplicate_request_id"] for item in body["items"]}
    assert dup_ids == {"A115", "B201", "B205", "B209", "B213", "B216"}

    b201 = next(item for item in body["items"] if item["duplicate_request_id"] == "B201")
    assert b201["original_request_id"] == "A101"
    assert b201["original_source_crm"] == "CRM1"
    assert b201["duplicate_source_crm"] == "CRM2"


def test_summary_endpoint_overall_and_by_source(client: TestClient) -> None:
    client.post("/crm/import")

    overall_res = client.get("/summary")
    assert overall_res.status_code == 200
    overall = overall_res.json()
    assert overall["source_crm_filter"] is None
    assert overall["total_unique_requests"] == 28
    assert overall["total_duplicate_records"] == 6
    assert overall["total_imported_records"] == 34
    assert (
        overall["open_requests"] + overall["closed_requests"] + overall["pending_requests"]
        == overall["total_unique_requests"]
    )
    assert overall["requests_by_crm_source"] == {"CRM1": 16, "CRM2": 12}
    assert sum(overall["requests_by_issue_category"].values()) == 28

    crm1_res = client.get("/summary?source_crm=CRM1")
    assert crm1_res.status_code == 200
    crm1 = crm1_res.json()
    assert crm1["source_crm_filter"] == "CRM1"
    assert crm1["total_unique_requests"] == 16
    assert crm1["total_duplicate_records"] == 1
    assert crm1["total_imported_records"] == 17
    assert crm1["requests_by_crm_source"] == {"CRM1": 16}

    crm2_res = client.get("/summary?source_crm=CRM2")
    assert crm2_res.status_code == 200
    crm2 = crm2_res.json()
    assert crm2["source_crm_filter"] == "CRM2"
    assert crm2["total_unique_requests"] == 12
    assert crm2["total_duplicate_records"] == 5
    assert crm2["total_imported_records"] == 17


def test_import_history_and_custom_json_payload(client: TestClient) -> None:
    custom_payload = [
        {
            "ticket_id": "C901",
            "customer_name": "Custom User",
            "email": "custom@example.com",
            "issue": "Wi-Fi dropping intermittently",
            "status": "Open",
        },
        {
            "ticket_id": "C902",
            "customer_name": "Bad User",
            "email": "invalid-email",
            "issue": "Broken login",
            "status": "Open",
        },
    ]
    res = client.post("/crm/import/CRM1", json=custom_payload)
    assert res.status_code == 200
    body = res.json()
    assert body["inserted_count"] == 1
    assert body["invalid_count"] == 1

    history = client.get("/imports")
    assert history.status_code == 200
    assert len(history.json()) == 1
    assert history.json()[0]["source_crm"] == "CRM1"


def test_error_handling_invalid_inputs_and_malformed_json(
    client: TestClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bad_source = client.post("/crm/import/CRM3")
    assert bad_source.status_code == 400
    assert "Unsupported CRM source" in bad_source.json()["error"]

    bad_json_body = client.post(
        "/crm/import/CRM1",
        content="{not valid json",
        headers={"Content-Type": "application/json"},
    )
    assert bad_json_body.status_code == 422
    assert "error" in bad_json_body.json()

    not_found_route = client.get("/nonexistent-endpoint")
    assert not_found_route.status_code == 404

    bad_sort = client.get("/requests?sort_by=nonexistent_column")
    assert bad_sort.status_code == 422

    bad_file = tmp_path / "broken_crm1.json"
    bad_file.write_text("{broken json", encoding="utf-8")
    monkeypatch.setattr(settings, "crm1_file", bad_file)
    malformed_file_res = client.post("/crm/import/CRM1")
    assert malformed_file_res.status_code == 400
    assert "Malformed JSON" in malformed_file_res.json()["error"]

