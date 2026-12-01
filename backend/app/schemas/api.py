"""Request and response schemas for Phase 1 APIs."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class RepositoryURLRequest(BaseModel):
    """Input payload containing a public GitHub repository URL."""

    url: str = Field(..., min_length=10, max_length=512, examples=["https://github.com/pallets/click"])


class RepositoryValidateResponse(BaseModel):
    """Validated GitHub repository metadata preview."""

    valid: bool
    owner: str
    name: str
    full_name: str
    url: str
    description: str | None = None
    default_branch: str
    primary_language: str | None = None
    license_spdx: str | None = None
    stars_count: int
    forks_count: int
    open_issues_count: int
    size_kb: int


class IngestResponse(BaseModel):
    """Response returned when an ingestion job is queued/started."""

    repository_id: int
    full_name: str
    job_id: int
    status: str
    stage: str


class IngestionJobRead(BaseModel):
    """Ingestion job execution record."""

    id: int
    repository_id: int
    status: str
    stage: str
    started_at: datetime
    finished_at: datetime | None = None
    cursor_state: dict[str, Any]
    records_processed: dict[str, Any]
    error_message: str | None = None


class DataQualityReportRead(BaseModel):
    """Data quality audit record."""

    id: int
    ingestion_job_id: int
    repository_id: int
    checked_at: datetime
    total_records: int
    commits_checked: int
    issues_checked: int
    prs_checked: int
    missing_timestamps: int
    missing_authors: int
    duplicates_skipped: int
    orphaned_references: int
    prs_filtered_from_issues: int
    warnings: list[str]
    summary: dict[str, Any]


class RepositoryListItem(BaseModel):
    """Tracked repository summary for list views."""

    id: int
    full_name: str
    url: str
    description: str | None = None
    primary_language: str | None = None
    license_spdx: str | None = None
    stars_count: int
    forks_count: int
    last_synced_at: datetime | None = None
    commits_count: int
    issues_count: int
    pull_requests_count: int
    releases_count: int
    contributors_count: int
    latest_job_status: str | None = None
    latest_job_id: int | None = None
