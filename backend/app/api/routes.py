"""Phase 1 REST API routes under /api/v1."""

import asyncio
import logging
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, status
from sqlalchemy import func, select, text

from app.analytics.service import compare_repositories, compute_repository_analytics
from app.api.dependencies import DBSession, get_repo_or_404
from app.core.database import SessionLocal
from app.etl.pipeline import RepositoryETLPipeline
from app.ingestion.github_client import (
    GitHubAPIError,
    GitHubClient,
    GitHubRateLimitError,
    GitHubRepoNotFoundError,
)
from app.ingestion.url_validator import (
    InvalidGitHubURLError,
    ParsedGitHubRepo,
    parse_github_repo_url,
)
from app.models.entities import (
    Commit,
    Contributor,
    DataQualityReport,
    IngestionJob,
    Issue,
    PullRequest,
    Release,
    Repository,
)
from app.schemas.api import (
    DataQualityReportRead,
    IngestionJobRead,
    IngestResponse,
    RepositoryListItem,
    RepositoryURLRequest,
    RepositoryValidateResponse,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1")


def _run_ingestion_worker(
    parsed: ParsedGitHubRepo, repo_meta: dict[str, Any], job_id: int
) -> None:
    """Execute ETL ingestion in a background thread with an isolated DB session."""
    db = SessionLocal()
    try:
        pipeline = RepositoryETLPipeline(db=db)
        asyncio.run(pipeline.run_ingestion(parsed=parsed, repo_meta=repo_meta, job_id=job_id))
    except Exception:
        logger.exception("Unhandled error in background ingestion worker for job %s", job_id)
    finally:
        db.close()


@router.get("/health")
async def health_check(db: DBSession) -> dict[str, Any]:
    """Verify API health, database connectivity, and GitHub authentication status."""
    db.execute(text("SELECT 1"))
    gh = GitHubClient()
    rate_info: dict[str, Any] = {"authenticated": gh.authenticated}
    try:
        rate_info = await gh.get_rate_limit()
    except GitHubAPIError as exc:
        rate_info["error"] = str(exc)
    return {"status": "ok", "database": "connected", "github": rate_info}


@router.post("/repositories/validate", response_model=RepositoryValidateResponse)
async def validate_repository(payload: RepositoryURLRequest) -> RepositoryValidateResponse:
    """Validate a public GitHub URL and preview repository metadata."""
    try:
        parsed = parse_github_repo_url(payload.url)
    except InvalidGitHubURLError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    gh = GitHubClient()
    try:
        meta = await gh.get_repository(parsed.owner, parsed.name)
    except GitHubRepoNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except GitHubRateLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
        ) from exc
    except GitHubAPIError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    license_info = meta.get("license") or {}
    return RepositoryValidateResponse(
        valid=True,
        owner=parsed.owner,
        name=parsed.name,
        full_name=meta.get("full_name") or parsed.full_name,
        url=meta.get("html_url") or parsed.html_url,
        description=meta.get("description"),
        default_branch=meta.get("default_branch") or "main",
        primary_language=meta.get("language"),
        license_spdx=license_info.get("spdx_id"),
        stars_count=int(meta.get("stargazers_count") or 0),
        forks_count=int(meta.get("forks_count") or 0),
        open_issues_count=int(meta.get("open_issues_count") or 0),
        size_kb=int(meta.get("size") or 0),
    )


@router.post(
    "/repositories/ingest",
    response_model=IngestResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def ingest_repository(
    payload: RepositoryURLRequest,
    background_tasks: BackgroundTasks,
    db: DBSession,
) -> IngestResponse:
    """Validate URL, create/update repository record, and enqueue ETL ingestion job."""
    try:
        parsed = parse_github_repo_url(payload.url)
    except InvalidGitHubURLError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    gh = GitHubClient()
    try:
        meta = await gh.get_repository(parsed.owner, parsed.name)
    except GitHubRepoNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except GitHubRateLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
        ) from exc
    except GitHubAPIError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    pipeline = RepositoryETLPipeline(db=db, github_client=gh)
    repo = pipeline.upsert_repository_metadata(parsed, meta)

    active_job = db.scalar(
        select(IngestionJob)
        .where(
            IngestionJob.repository_id == repo.id,
            IngestionJob.status.in_(["queued", "running"]),
        )
        .order_by(IngestionJob.started_at.desc())
    )
    if active_job is not None:
        return IngestResponse(
            repository_id=repo.id,
            full_name=repo.full_name,
            job_id=active_job.id,
            status=active_job.status,
            stage=active_job.stage,
        )

    job = IngestionJob(repository_id=repo.id, status="queued", stage="queued")
    db.add(job)
    db.commit()
    db.refresh(job)

    background_tasks.add_task(_run_ingestion_worker, parsed, meta, job.id)
    return IngestResponse(
        repository_id=repo.id,
        full_name=repo.full_name,
        job_id=job.id,
        status=job.status,
        stage=job.stage,
    )


@router.get("/repositories", response_model=list[RepositoryListItem])
def list_repositories(db: DBSession) -> list[RepositoryListItem]:
    """List all tracked repositories with counts and latest ingestion status."""
    repos = db.scalars(select(Repository).order_by(Repository.updated_at.desc())).all()
    if not repos:
        return []

    def _count_map(model_cls) -> dict[int, int]:
        rows = db.execute(
            select(model_cls.repository_id, func.count(model_cls.id)).group_by(
                model_cls.repository_id
            )
        ).all()
        return {int(rid): int(cnt) for rid, cnt in rows}

    commits_map = _count_map(Commit)
    issues_map = _count_map(Issue)
    prs_map = _count_map(PullRequest)
    rels_map = _count_map(Release)
    contrib_map = _count_map(Contributor)

    latest_jobs: dict[int, IngestionJob] = {}
    for job in db.scalars(select(IngestionJob).order_by(IngestionJob.id.desc())).all():
        latest_jobs.setdefault(job.repository_id, job)

    items: list[RepositoryListItem] = []
    for repo in repos:
        latest_job = latest_jobs.get(repo.id)
        items.append(
            RepositoryListItem(
                id=repo.id,
                full_name=repo.full_name,
                url=repo.url,
                description=repo.description,
                primary_language=repo.primary_language,
                license_spdx=repo.license_spdx,
                stars_count=repo.stars_count,
                forks_count=repo.forks_count,
                last_synced_at=repo.last_synced_at,
                commits_count=commits_map.get(repo.id, 0),
                issues_count=issues_map.get(repo.id, 0),
                pull_requests_count=prs_map.get(repo.id, 0),
                releases_count=rels_map.get(repo.id, 0),
                contributors_count=contrib_map.get(repo.id, 0),
                latest_job_status=latest_job.status if latest_job else None,
                latest_job_id=latest_job.id if latest_job else None,
            )
        )
    return items


@router.get("/repositories/{repo_id}", response_model=RepositoryListItem)
def get_repository(repo_id: int, db: DBSession) -> RepositoryListItem:
    """Get summary metadata for one repository."""
    repo = get_repo_or_404(db, repo_id)
    commits_cnt = db.scalar(select(func.count(Commit.id)).where(Commit.repository_id == repo.id)) or 0
    issues_cnt = db.scalar(select(func.count(Issue.id)).where(Issue.repository_id == repo.id)) or 0
    prs_cnt = db.scalar(select(func.count(PullRequest.id)).where(PullRequest.repository_id == repo.id)) or 0
    rels_cnt = db.scalar(select(func.count(Release.id)).where(Release.repository_id == repo.id)) or 0
    contrib_cnt = db.scalar(select(func.count(Contributor.id)).where(Contributor.repository_id == repo.id)) or 0
    latest_job = db.scalar(
        select(IngestionJob)
        .where(IngestionJob.repository_id == repo.id)
        .order_by(IngestionJob.id.desc())
    )
    return RepositoryListItem(
        id=repo.id,
        full_name=repo.full_name,
        url=repo.url,
        description=repo.description,
        primary_language=repo.primary_language,
        license_spdx=repo.license_spdx,
        stars_count=repo.stars_count,
        forks_count=repo.forks_count,
        last_synced_at=repo.last_synced_at,
        commits_count=int(commits_cnt),
        issues_count=int(issues_cnt),
        pull_requests_count=int(prs_cnt),
        releases_count=int(rels_cnt),
        contributors_count=int(contrib_cnt),
        latest_job_status=latest_job.status if latest_job else None,
        latest_job_id=latest_job.id if latest_job else None,
    )


@router.get("/repositories/{repo_id}/jobs", response_model=list[IngestionJobRead])
def list_repository_jobs(repo_id: int, db: DBSession) -> list[IngestionJobRead]:
    """Return ingestion job history for a repository."""
    get_repo_or_404(db, repo_id)
    jobs = db.scalars(
        select(IngestionJob)
        .where(IngestionJob.repository_id == repo_id)
        .order_by(IngestionJob.id.desc())
        .limit(25)
    ).all()
    return [
        IngestionJobRead(
            id=j.id,
            repository_id=j.repository_id,
            status=j.status,
            stage=j.stage,
            started_at=j.started_at,
            finished_at=j.finished_at,
            cursor_state=j.cursor_state,
            records_processed=j.records_processed,
            error_message=j.error_message,
        )
        for j in jobs
    ]


@router.get("/jobs/{job_id}", response_model=IngestionJobRead)
def get_job_status(job_id: int, db: DBSession) -> IngestionJobRead:
    """Return status of a single ingestion job."""
    job = db.get(IngestionJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job id={job_id} not found.")
    return IngestionJobRead(
        id=job.id,
        repository_id=job.repository_id,
        status=job.status,
        stage=job.stage,
        started_at=job.started_at,
        finished_at=job.finished_at,
        cursor_state=job.cursor_state,
        records_processed=job.records_processed,
        error_message=job.error_message,
    )


@router.get("/repositories/{repo_id}/quality", response_model=list[DataQualityReportRead])
def list_quality_reports(
    repo_id: int, db: DBSession
) -> list[DataQualityReportRead]:
    """Return data quality reports generated for a repository."""
    get_repo_or_404(db, repo_id)
    reports = db.scalars(
        select(DataQualityReport)
        .where(DataQualityReport.repository_id == repo_id)
        .order_by(DataQualityReport.id.desc())
        .limit(20)
    ).all()
    return [
        DataQualityReportRead(
            id=r.id,
            ingestion_job_id=r.ingestion_job_id,
            repository_id=r.repository_id,
            checked_at=r.checked_at,
            total_records=r.total_records,
            commits_checked=r.commits_checked,
            issues_checked=r.issues_checked,
            prs_checked=r.prs_checked,
            missing_timestamps=r.missing_timestamps,
            missing_authors=r.missing_authors,
            duplicates_skipped=r.duplicates_skipped,
            orphaned_references=r.orphaned_references,
            prs_filtered_from_issues=r.prs_filtered_from_issues,
            warnings=r.warnings,
            summary=r.summary,
        )
        for r in reports
    ]


@router.get("/repositories/{repo_id}/analytics")
def get_repository_analytics(repo_id: int, db: DBSession) -> dict[str, Any]:
    """Calculate repository health analytics from stored historical records."""
    repo = get_repo_or_404(db, repo_id)
    return compute_repository_analytics(db, repo)


@router.get("/analytics/compare")
def compare_multiple_repositories(
    db: DBSession,
    repo_ids: Annotated[str, Query(description="Comma-separated repository IDs, e.g. 1,2")],
) -> dict[str, Any]:
    """Compare 2+ repositories using raw and scale-normalized indicators."""
    try:
        parsed_ids = [int(x.strip()) for x in repo_ids.split(",") if x.strip()]
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="repo_ids must be comma-separated integers.",
        ) from exc

    if not parsed_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide at least one repository ID.",
        )

    repos = db.scalars(select(Repository).where(Repository.id.in_(parsed_ids))).all()
    if len(repos) != len(set(parsed_ids)):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="One or more requested repository IDs were not found.",
        )

    return compare_repositories(db, list(repos))
