"""End-to-end ETL, Data Quality, Analytics, and API workflow tests."""

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.analytics.service import compare_repositories, compute_repository_analytics
from app.core.database import Base, get_db
from app.etl.pipeline import RepositoryETLPipeline
from app.ingestion.git_client import GitRepoClient
from app.ingestion.github_client import PageResult
from app.ingestion.url_validator import parse_github_repo_url
from app.main import app
from app.models.entities import Commit, DataQualityReport, Issue, PullRequest


class StubGitHubClient:
    """Deterministic stub GitHub API client simulating real GitHub responses."""

    authenticated = True

    async def get_rate_limit(self) -> dict[str, Any]:
        return {"authenticated": True, "limit": 5000, "remaining": 4990, "reset_at": None}

    async def get_repository(self, owner: str, name: str) -> dict[str, Any]:
        return {
            "full_name": f"{owner}/{name}",
            "html_url": f"https://github.com/{owner}/{name}",
            "description": "Sample Python repository",
            "default_branch": "main",
            "language": "Python",
            "license": {"spdx_id": "MIT"},
            "stargazers_count": 1200,
            "forks_count": 150,
            "open_issues_count": 5,
            "size": 512,
            "created_at": "2024-01-01T00:00:00Z",
            "pushed_at": "2025-03-01T14:00:00Z",
        }

    async def fetch_paginated(
        self, path: str, params: dict[str, Any] | None = None, etag: str | None = None, max_pages: int = 10
    ) -> PageResult:
        if path.endswith("/issues"):
            return PageResult(
                items=[
                    {
                        "id": 101,
                        "number": 1,
                        "title": "Crash on empty input",
                        "state": "closed",
                        "labels": [{"name": "bug"}],
                        "user": {"id": 10, "login": "alice"},
                        "created_at": "2025-01-12T00:00:00Z",
                        "closed_at": "2025-01-13T00:00:00Z",
                        "updated_at": "2025-01-13T00:00:00Z",
                    },
                    {
                        "id": 102,
                        "number": 2,
                        "title": "PR mixed into /issues response",
                        "state": "closed",
                        "pull_request": {"url": "https://api.github.com/pulls/2"},
                        "labels": [],
                        "user": {"id": 11, "login": "bob"},
                        "created_at": "2025-02-01T00:00:00Z",
                        "closed_at": "2025-02-02T00:00:00Z",
                        "updated_at": "2025-02-02T00:00:00Z",
                    },
                    {
                        "id": 103,
                        "number": 3,
                        "title": "Open documentation request",
                        "state": "open",
                        "labels": [{"name": "docs"}],
                        "user": {"id": 10, "login": "alice"},
                        "created_at": "2025-02-20T00:00:00Z",
                        "closed_at": None,
                        "updated_at": "2025-02-21T00:00:00Z",
                    },
                ],
                etag='"issues-v1"',
                not_modified=False,
                truncated_by_cap=False,
                rate_remaining=4988,
            )
        if path.endswith("/pulls"):
            return PageResult(
                items=[
                    {
                        "id": 201,
                        "number": 2,
                        "title": "Fix crash on empty input",
                        "state": "closed",
                        "labels": [{"name": "bug"}],
                        "user": {"id": 11, "login": "bob"},
                        "created_at": "2025-02-01T00:00:00Z",
                        "merged_at": "2025-02-01T12:00:00Z",
                        "closed_at": "2025-02-01T12:00:00Z",
                        "updated_at": "2025-02-01T12:00:00Z",
                        "merge_commit_sha": "deadbeef" * 5,
                    },
                    {
                        "id": 202,
                        "number": 4,
                        "title": "Closed unmerged PR with ephemeral merge_commit_sha",
                        "state": "closed",
                        "labels": [],
                        "user": {"id": 11, "login": "bob"},
                        "created_at": "2025-02-05T00:00:00Z",
                        "merged_at": None,
                        "closed_at": "2025-02-06T00:00:00Z",
                        "updated_at": "2025-02-06T00:00:00Z",
                        "merge_commit_sha": "cafebabe" * 5,
                    },
                ],
                etag='"pulls-v1"',
                not_modified=False,
                truncated_by_cap=False,
                rate_remaining=4987,
            )
        if path.endswith("/releases"):
            return PageResult(
                items=[
                    {
                        "id": 301,
                        "tag_name": "v0.1.0",
                        "name": "Initial Release",
                        "created_at": "2025-01-20T00:00:00Z",
                        "published_at": "2025-01-20T01:00:00Z",
                        "prerelease": False,
                        "draft": False,
                    },
                    {
                        "id": 302,
                        "tag_name": "v0.2.0",
                        "name": "Second Release",
                        "created_at": "2025-02-20T00:00:00Z",
                        "published_at": "2025-02-20T01:00:00Z",
                        "prerelease": False,
                        "draft": False,
                    },
                ],
                etag='"rel-v1"',
                not_modified=False,
                truncated_by_cap=False,
                rate_remaining=4986,
            )
        raise AssertionError(f"Unexpected path {path}")


class LocalCloneGitClient(GitRepoClient):
    """Points sync_bare_repo to the local fixture bare repository."""

    def __init__(self, cache_dir: Path, bare_path: Path) -> None:
        super().__init__(cache_dir)
        self._bare_path = bare_path

    def sync_bare_repo(self, clone_url: str, full_name: str) -> Path:
        return self._bare_path


async def test_etl_pipeline_analytics_and_dq(
    db_session: Session, sample_git_repo: Path, tmp_path: Path
) -> None:
    parsed = parse_github_repo_url("https://github.com/example/sample")
    stub_gh = StubGitHubClient()
    meta = await stub_gh.get_repository(parsed.owner, parsed.name)

    pipeline = RepositoryETLPipeline(
        db=db_session,
        github_client=stub_gh,  # type: ignore[arg-type]
        git_client=LocalCloneGitClient(tmp_path / "repos", sample_git_repo),
    )
    job = await pipeline.run_ingestion(parsed, meta)
    assert job.status == "completed"
    assert job.records_processed["commits"] == 3
    assert job.records_processed["issues"] == 2  # PR #2 was filtered out!
    assert job.records_processed["pull_requests"] == 2
    assert job.records_processed["releases"] == 2

    dq = db_session.scalar(select(DataQualityReport))
    assert dq is not None
    assert dq.prs_filtered_from_issues == 1
    assert dq.orphaned_references == 1  # only merged PR deadbeef*5 counts; unmerged cafebabe*5 ignored

    # Re-running ingestion skips already-loaded commits cleanly (idempotent)
    job2 = await pipeline.run_ingestion(parsed, meta)
    assert job2.status == "completed"
    assert job2.records_processed["commits"] == 0
    assert len(db_session.scalars(select(Commit)).all()) == 3
    assert len(db_session.scalars(select(Issue)).all()) == 2
    assert len(db_session.scalars(select(PullRequest)).all()) == 2

    # Verify analytics calculation
    repo = job.repository
    analytics = compute_repository_analytics(db_session, repo)
    assert analytics["overview"]["total_commits"] == 3
    assert analytics["issue_analytics"]["open_issues"] == 1
    assert analytics["issue_analytics"]["closed_issues"] == 1
    assert analytics["issue_analytics"]["bug_labeled_issues"] == 1
    assert analytics["issue_analytics"]["median_resolution_hours"] == 24.0
    assert analytics["pull_request_analytics"]["merged_prs"] == 1
    assert analytics["pull_request_analytics"]["median_merge_hours"] == 12.0
    assert analytics["release_analytics"]["total_releases"] == 2
    assert analytics["contributor_analytics"]["active_commit_authors"] == 2

    # Verify multi-repo comparison
    cmp_data = compare_repositories(db_session, [repo])
    assert len(cmp_data["repositories"]) == 1
    norm = cmp_data["repositories"][0]["normalized_metrics"]
    assert norm["commits_per_active_author"] == 1.5
    assert norm["pr_merge_rate_pct"] == 50.0


def test_api_endpoints_end_to_end(
    sample_git_repo: Path, tmp_path: Path, monkeypatch
) -> None:
    db_file = tmp_path / "api_e2e.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        s = TestingSession()
        try:
            yield s
        finally:
            s.close()

    monkeypatch.setattr("app.api.routes.GitHubClient", StubGitHubClient)
    monkeypatch.setattr("app.etl.pipeline.GitHubClient", StubGitHubClient)
    monkeypatch.setattr("app.api.routes.SessionLocal", TestingSession)
    monkeypatch.setattr(
        "app.etl.pipeline.GitRepoClient",
        lambda cache_dir: LocalCloneGitClient(cache_dir, sample_git_repo),
    )
    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as client:
            h = client.get("/api/v1/health")
            assert h.status_code == 200
            assert h.json()["database"] == "connected"

            bad = client.post("/api/v1/repositories/validate", json={"url": "https://gitlab.com/a/b"})
            assert bad.status_code == 400

            val = client.post(
                "/api/v1/repositories/validate",
                json={"url": "https://github.com/example/sample"},
            )
            assert val.status_code == 200
            assert val.json()["full_name"] == "example/sample"

            ing = client.post(
                "/api/v1/repositories/ingest",
                json={"url": "https://github.com/example/sample"},
            )
            assert ing.status_code == 202
            repo_id = ing.json()["repository_id"]
            job_id = ing.json()["job_id"]

            job_resp = client.get(f"/api/v1/jobs/{job_id}")
            assert job_resp.status_code == 200
            assert job_resp.json()["status"] == "completed"

            repos = client.get("/api/v1/repositories").json()
            assert len(repos) == 1
            assert repos[0]["commits_count"] == 3

            quality = client.get(f"/api/v1/repositories/{repo_id}/quality").json()
            assert len(quality) == 1
            assert quality[0]["prs_filtered_from_issues"] == 1

            analytics = client.get(f"/api/v1/repositories/{repo_id}/analytics").json()
            assert analytics["overview"]["total_commits"] == 3
            assert analytics["issue_analytics"]["bug_labeled_issues"] == 1

            cmp_resp = client.get(f"/api/v1/analytics/compare?repo_ids={repo_id}")
            assert cmp_resp.status_code == 200
            assert cmp_resp.json()["repositories"][0]["raw_metrics"]["total_commits"] == 3
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
