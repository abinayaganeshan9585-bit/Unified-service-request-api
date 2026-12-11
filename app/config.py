"""Application configuration and constants."""

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables or defaults."""

    app_name: str = "Unified Service Request API"
    app_version: str = "1.0.0"
    app_description: str = (
        "REST API integrating two mock CRM systems into a unified service "
        "request management system with normalization, duplicate detection, "
        "and SQLite persistence."
    )
    database_url: str = f"sqlite:///{(BASE_DIR / 'service_requests.db').as_posix()}"
    mock_data_dir: Path = BASE_DIR / "mock_data"
    crm1_file: Path = BASE_DIR / "mock_data" / "crm1.json"
    crm2_file: Path = BASE_DIR / "mock_data" / "crm2.json"
    default_page_size: int = 20
    max_page_size: int = 100
    duplicate_similarity_threshold: float = 0.90

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()

SUPPORTED_CRMS = ("CRM1", "CRM2")
VALID_STATUSES = ("Open", "Closed", "Pending")

