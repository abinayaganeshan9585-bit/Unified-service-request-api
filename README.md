# Unified Service Request API – Integration of Two Mock CRM Systems

A complete FastAPI backend service that ingests customer service requests from two heterogeneous mock CRM systems (`CRM1` and `CRM2`), normalizes differing schemas into a canonical format, detects intra-CRM and cross-CRM duplicate tickets without merging distinct issues from the same customer, persists unified records in SQLite via SQLAlchemy, and exposes REST endpoints for retrieval, updates, duplicate inspection, and real-time analytics.

---

## 1. Problem Statement

Organizations migrating or operating across multiple CRM platforms frequently face fragmented customer support data:
- Different CRM tools use incompatible field names (`ticket_id` vs `case_no`, `customer_name` vs `client`, `issue` vs `description`).
- Inconsistent casing, extra whitespace, and status synonyms (`open`, `In Progress`, `resolved`) prevent reliable reporting.
- Duplicate tickets are logged across systems when customers follow up through multiple channels, inflating metrics and splitting agent context.

This API unifies both CRM feeds into a single source of truth backed by SQLite, while preserving original CRM source identifiers and raw JSON payloads.

---

## 2. Architecture

```text
+--------------------+      +--------------------+
| mock_data/crm1.json|      | mock_data/crm2.json|
| (or JSON POST body)|      | (or JSON POST body)|
+---------+----------+      +---------+----------+
          |                           |
          +-------------+-------------+
                        v
            +-----------------------+
            |   app/routes.py       |  FastAPI REST Layer + Validation
            +-----------+-----------+
                        v
            +-----------------------+
            |   app/services.py     |  Transaction & Aggregation Logic
            +-----+-----------+-----+
                  |           |
      +-----------+           +-----------+
      v                                   v
+-------------------+           +-------------------+
| app/normalizer.py |           | app/duplicate.py  |
| - Field mapping   |           | - Idempotency     |
| - Email/Status    |           | - Email + Issue   |
| - Categorization  |           | - Name + Issue    |
+-------------------+           +-------------------+
                  |           |
                  v           v
            +-----------------------+
            | app/models.py         |  SQLAlchemy ORM (SQLite)
            | - service_requests    |
            | - duplicate_records   |
            | - import_history      |
            +-----------------------+
```

### Project Structure

```text
.
├── app/
│   ├── __init__.py
│   ├── config.py        # Runtime settings, file paths, thresholds
│   ├── database.py      # SQLAlchemy engine, PRAGMA foreign_keys, session lifecycle
│   ├── duplicate.py     # Duplicate detection rules and similarity scoring
│   ├── main.py          # FastAPI app factory, lifespan, global exception handlers
│   ├── models.py        # SQLAlchemy ORM models (ServiceRequest, DuplicateRecord, ImportHistory)
│   ├── normalizer.py    # Schema mapping, cleaning, validation, issue categorization
│   ├── routes.py        # REST API endpoints and OpenAPI schemas
│   ├── schemas.py       # Pydantic request/response contracts
│   └── services.py      # Transactional import, query, update, and SQLite summary logic
├── mock_data/
│   ├── crm1.json        # 18 realistic CRM1 records (including duplicates & 1 invalid record)
│   └── crm2.json        # 18 realistic CRM2 records (including cross-CRM duplicates & 1 invalid record)
├── postman/
│   └── Unified_Service_Request_API.postman_collection.json
├── tests/
│   ├── conftest.py      # Isolated temporary SQLite test database fixture
│   ├── test_api.py      # End-to-end API & error-handling tests
│   ├── test_duplicates.py
│   └── test_normalizer.py
├── .gitignore
├── README.md
├── requirements.txt
└── run.py               # Uvicorn launcher
```

---

## 3. Technology Stack

- **Language:** Python 3.13 (compatible with Python 3.10+)
- **Backend Framework:** FastAPI
- **ASGI Server:** Uvicorn
- **Database:** SQLite
- **ORM:** SQLAlchemy 2.0
- **Validation & Settings:** Pydantic & Pydantic Settings
- **API Documentation:** Swagger UI (`/docs`) & ReDoc (`/redoc`)
- **Testing:** Pytest & Postman (`postman/Unified_Service_Request_API.postman_collection.json`)

---

## 4. Installation & Setup (Windows / VS Code)

Open the project folder in VS Code and run the following commands in the PowerShell terminal:

```powershell
# 1. Create a virtual environment
python -m venv .venv

# 2. Activate the virtual environment (PowerShell)
.\.venv\Scripts\Activate.ps1

# 3. Install dependencies
pip install -r requirements.txt
```

---

## 5. Running the Application

Start the FastAPI server with Uvicorn:

```powershell
# Option A: Using uvicorn directly
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

# Option B: Using run.py
python run.py
```

Once running:
- **API Base URL:** `http://127.0.0.1:8000`
- **Swagger UI:** `http://127.0.0.1:8000/docs`
- **ReDoc:** `http://127.0.0.1:8000/redoc`

The SQLite database (`service_requests.db`) is automatically initialized on startup.

---

## 6. Database Design

Three SQLite tables are managed in `app/models.py`:

1. **`service_requests`**
   - Stores canonical, deduplicated service requests.
   - Columns: `id` (PK), `request_id`, `source_crm`, `customer_name`, `email`, `issue_description`, `issue_category`, `normalized_issue`, `normalized_customer_name`, `status`, `raw_payload`, `created_at`, `updated_at`.
   - Constraints: `UNIQUE(source_crm, request_id)` (`uq_source_request_id`), `CHECK(status IN ('Open', 'Closed', 'Pending'))`, `CHECK(source_crm IN ('CRM1', 'CRM2'))`.

2. **`duplicate_records`**
   - Stores detected duplicate submissions while preserving original CRM data (`raw_payload`) and linking back to the canonical `service_requests.id`.
   - Columns: `id` (PK), `original_service_request_id` (FK -> `service_requests.id`), `original_request_id`, `original_source_crm`, `duplicate_request_id`, `duplicate_source_crm`, `customer_name`, `email`, `issue_description`, `status`, `match_reason`, `similarity_score`, `raw_payload`, `import_history_id` (FK -> `import_history.id`), `detected_at`.
   - Constraints: `UNIQUE(duplicate_source_crm, duplicate_request_id)` (`uq_duplicate_source_request_id`).

3. **`import_history`**
   - Tracks every import batch execution.
   - Columns: `id` (PK), `source_crm`, `total_processed`, `inserted_count`, `duplicate_count`, `already_imported_count`, `invalid_count`, `status`, `error_details`, `imported_at`.

---

## 7. Data Normalization & Duplicate Detection Logic

### Normalization (`app/normalizer.py`)
- Maps `CRM1` (`ticket_id`, `customer_name`, `email`, `issue`, `status`) and `CRM2` (`case_no`, `client`, `email_address`, `description`, `case_status`) to the unified schema.
- Collapses extra whitespace and trims strings.
- Lowercases and validates email addresses against an email format regex.
- Standardizes status aliases (`open`, `new`, `reopened` -> `Open`; `closed`, `resolved`, `done`, `completed` -> `Closed`; `pending`, `in progress`, `waiting`, `on hold` -> `Pending`).
- Categorizes issues deterministically (`Network`, `Billing`, `Account & Access`, `Hardware`, `Security`, `Performance`, `Software & Bug`, `General`).
- Preserves the original JSON object in `raw_payload` and rejects records missing required fields with explicit error details.

### Duplicate Detection (`app/duplicate.py`)
1. **Idempotent Re-Import Check:** If `(source_crm, request_id)` already exists in `service_requests` or `duplicate_records`, the record is counted under `already_imported_count` and skipped safely.
2. **Normalized Issue Matching:** Issue descriptions are lowercased, stripped of punctuation, and whitespace-collapsed (`normalized_issue`). Similarity is computed via exact match, token-set equality, or `SequenceMatcher` ratio (threshold `0.90`).
3. **Business Rules:**
   - **Rule A:** Same standardized `email` AND matching/similar `normalized_issue` -> Duplicate.
   - **Rule B:** Same `normalized_customer_name` AND matching/similar `normalized_issue` -> Duplicate (catches customers using an alternate email across CRMs).
   - **Distinct Issues Preserved:** If the same customer (`arun@gmail.com`) submits `"Network problem"` (`A101`) and `"Monthly billing invoice shows wrong tax amount"` (`A112`), both remain separate canonical records.

---

## 8. API Endpoints & Examples

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Check API and SQLite connectivity |
| `POST` | `/crm/import` | Import both CRM1 and CRM2 datasets (or custom JSON body) |
| `POST` | `/crm/import/{source}` | Import a single CRM (`CRM1` or `CRM2`) |
| `GET` | `/requests` | List unified requests (pagination, filtering, sorting) |
| `GET` | `/requests/{request_id}` | Retrieve a single service request |
| `PATCH` | `/requests/{request_id}` | Update status or issue description |
| `GET` | `/duplicates` | List detected duplicate records with canonical links |
| `GET` | `/summary` | Dynamic SQLite metrics (supports `?source_crm=CRM1` or `CRM2`) |
| `GET` | `/imports` | View import execution history |

### Example: `POST /crm/import`
Imports `mock_data/crm1.json` and `mock_data/crm2.json` with no request body required:

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8000/crm/import" -Method Post
```

Response (`200 OK`):
```json
{
  "message": "CRM import completed.",
  "total_processed": 36,
  "total_inserted": 28,
  "total_duplicates": 6,
  "total_already_imported": 0,
  "total_invalid": 2,
  "sources": [
    {
      "source_crm": "CRM1",
      "import_history_id": 1,
      "total_processed": 18,
      "inserted_count": 16,
      "duplicate_count": 1,
      "already_imported_count": 0,
      "invalid_count": 1,
      "status": "PARTIAL",
      "invalid_records": [
        {
          "index": 17,
          "source_crm": "CRM1",
          "record_id": "A118",
          "error": "Field 'email' is required and cannot be empty."
        }
      ]
    },
    {
      "source_crm": "CRM2",
      "import_history_id": 2,
      "total_processed": 18,
      "inserted_count": 12,
      "duplicate_count": 5,
      "already_imported_count": 0,
      "invalid_count": 1,
      "status": "PARTIAL",
      "invalid_records": [
        {
          "index": 17,
          "source_crm": "CRM2",
          "record_id": "B218",
          "error": "Invalid status 'EscalatedXYZ'. Expected one of: Open, Closed, Pending."
        }
      ]
    }
  ]
}
```

### Example: `POST /crm/import/CRM1` (Custom JSON Payload)
```json
[
  {
    "ticket_id": "A999",
    "customer_name": "Test Customer",
    "email": "test.customer@example.com",
    "issue": "Network problem",
    "status": "Open"
  }
]
```

### Example: `GET /requests?source_crm=CRM1&status=Open&page=1&page_size=2`
Also supports `issue_category`, `email`, `search`, `sort_by`, and `sort_order`.

### Example: `GET /requests/A101`
```json
{
  "id": 1,
  "request_id": "A101",
  "source_crm": "CRM1",
  "customer_name": "Arun",
  "email": "arun@gmail.com",
  "issue_description": "Network problem",
  "issue_category": "Network",
  "status": "Open",
  "created_at": "2026-12-09T15:30:50.024852",
  "updated_at": "2026-12-09T15:30:50.024855"
}
```

### Example: `GET /summary`
```json
{
  "source_crm_filter": null,
  "total_imported_records": 34,
  "total_unique_requests": 28,
  "total_duplicate_records": 6,
  "open_requests": 11,
  "closed_requests": 8,
  "pending_requests": 9,
  "requests_by_crm_source": {
    "CRM1": 16,
    "CRM2": 12
  },
  "requests_by_issue_category": {
    "Billing": 6,
    "Network": 5,
    "Account & Access": 4,
    "Hardware": 4,
    "Software & Bug": 3,
    "General": 2,
    "Performance": 2,
    "Security": 2
  }
}
```

### Example: `GET /summary?source_crm=CRM1`
```json
{
  "source_crm_filter": "CRM1",
  "total_imported_records": 17,
  "total_unique_requests": 16,
  "total_duplicate_records": 1,
  "open_requests": 6,
  "closed_requests": 4,
  "pending_requests": 6,
  "requests_by_crm_source": {
    "CRM1": 16
  },
  "requests_by_issue_category": {
    "Network": 4,
    "Billing": 4,
    "Hardware": 2,
    "Account & Access": 2,
    "Software & Bug": 1,
    "Security": 1,
    "Performance": 1,
    "General": 1
  }
}
```

---

## 9. Running Tests

Tests use an isolated temporary SQLite database via `tests/conftest.py` (`tmp_path`) so production data in `service_requests.db` is never modified:

```powershell
python -m pytest -v
```

### Postman Testing
Import `postman/Unified_Service_Request_API.postman_collection.json` into Postman, ensure the server is running on `http://127.0.0.1:8000`, and execute the requests in order (starting with **Health Check** and **Import Both CRMs**).

---

## 10. Future Improvements

- Asynchronous CRM ingestion via background task queues (e.g., Celery or ARQ) for large batch uploads.
- Configurable CRM field mappings stored in database/YAML to onboard CRM3+ without code changes.
- Semantic/embedding-based duplicate detection for paraphrased customer complaints.
- Role-based authentication (JWT/OAuth2) and rate limiting for multi-tenant deployments.

