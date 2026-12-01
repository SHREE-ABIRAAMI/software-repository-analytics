"""Tests for Phase 2 static analysis, snapshot caching, traceability, and hotspots."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.analysis.snapshot_service import SnapshotAnalysisService
from app.analysis.static_analyzer import analyze_python_source
from app.core.database import Base, get_db
from app.hotspots.service import compute_maintenance_hotspots, get_static_complexity_trends
from app.ingestion.git_client import GitRepoClient
from app.main import app
from app.models.entities import (
    ChangedFile,
    Commit,
    Issue,
    PullRequest,
    PullRequestCommit,
    Repository,
)
from app.traceability.engine import TraceabilityEngine


class LocalBareGitClient(GitRepoClient):
    """Test helper pointing sync_bare_repo to fixture bare Git repo."""

    def __init__(self, cache_dir: Path, bare_path: Path) -> None:
        super().__init__(cache_dir)
        self._bare_path = bare_path

    def sync_bare_repo(self, clone_url: str, full_name: str) -> Path:
        return self._bare_path


def test_static_analyzer_radon_ast_and_tree_sitter_fallback() -> None:
    sample_py = """
import os
from pkg.sub import helper

class Engine:
    def run(self, items):
        total = 0
        for item in items:
            if item > 0:
                if item % 2 == 0:
                    total += item
        return total
"""
    res = analyze_python_source(sample_py, internal_roots={"pkg"})
    assert res.analysis_tool == "radon+ast"
    assert res.parse_status == "ok"
    assert res.class_count == 1
    assert res.function_count == 1
    assert res.import_count == 2
    assert res.internal_import_count == 1
    assert res.max_nesting_depth >= 3
    assert res.cyclomatic_complexity_max >= 4.0
    assert res.maintainability_index is not None

    legacy_py2 = "def old_fn(x):\n    print 'legacy python 2 syntax', x\n"
    fb = analyze_python_source(legacy_py2)
    assert fb.analysis_tool == "tree_sitter_fallback"
    assert fb.parse_status == "fallback"
    assert fb.function_count == 1


def test_snapshot_analysis_reproducibility_and_caching(
    db_session: Session, sample_git_repo: Path, tmp_path: Path
) -> None:
    repo = Repository(
        owner="example",
        name="sample",
        full_name="example/sample",
        url="https://github.com/example/sample",
    )
    db_session.add(repo)
    db_session.flush()

    git_cli = LocalBareGitClient(tmp_path / "repos", sample_git_repo)
    raw_commits = list(git_cli.iter_commits_numstat(sample_git_repo))
    for rc in raw_commits:
        c = Commit(
            repository_id=repo.id,
            sha=rc.sha,
            authored_at=rc.authored_at,
            committed_at=rc.committed_at,
            message=rc.message,
            files_changed_count=len(rc.changes),
        )
        db_session.add(c)
        db_session.flush()
        for ch in rc.changes:
            db_session.add(
                ChangedFile(
                    repository_id=repo.id,
                    commit_id=c.id,
                    file_path=ch.file_path,
                    previous_path=ch.previous_path,
                    change_type=ch.change_type,
                    additions=ch.additions,
                    deletions=ch.deletions,
                    is_binary=ch.is_binary,
                )
            )
    db_session.commit()

    svc = SnapshotAnalysisService(db=db_session, git_client=git_cli)
    first_run = svc.run_historical_snapshots(repo, max_snapshots=3)
    assert first_run["snapshots_processed"] == 3
    assert first_run["files_analyzed"] > 0

    second_run = svc.run_historical_snapshots(repo, max_snapshots=3)
    assert second_run["files_analyzed"] == 0
    assert second_run["files_cached"] == first_run["files_analyzed"]

    trends = get_static_complexity_trends(db_session, repo)
    assert len(trends["snapshot_trends"]) == 3
    assert len(trends["latest_files"]) >= 2


def test_traceability_confidence_rules_and_hotspots(db_session: Session) -> None:
    t0 = datetime(2025, 1, 10, tzinfo=UTC)
    repo = Repository(
        owner="example",
        name="trace",
        full_name="example/trace",
        url="https://github.com/example/trace",
    )
    db_session.add(repo)
    db_session.flush()

    c1 = Commit(
        repository_id=repo.id,
        sha="a" * 40,
        authored_at=t0 + timedelta(days=2),
        committed_at=t0 + timedelta(days=2),
        message="Fix parser crash (#10)",
        files_changed_count=1,
        insertions=12,
        deletions=4,
    )
    c2 = Commit(
        repository_id=repo.id,
        sha="b" * 40,
        authored_at=t0 - timedelta(days=30),
        committed_at=t0 - timedelta(days=30),
        message="Old unrelated commit",
        files_changed_count=1,
        insertions=5,
        deletions=1,
    )
    db_session.add_all([c1, c2])
    db_session.flush()

    db_session.add(
        ChangedFile(
            repository_id=repo.id,
            commit_id=c1.id,
            file_path="src/parser.py",
            change_type="M",
            additions=12,
            deletions=4,
        )
    )

    iss_bug = Issue(
        repository_id=repo.id,
        github_issue_id=1001,
        number=1,
        title="Parser crash on empty token",
        state="closed",
        labels=["bug"],
        created_at=t0,
        closed_at=t0 + timedelta(days=2),
        updated_at=t0 + timedelta(days=2),
    )
    iss_unmapped = Issue(
        repository_id=repo.id,
        github_issue_id=1002,
        number=2,
        title="Unlinked bug issue",
        state="closed",
        labels=["type: bug"],
        created_at=t0 + timedelta(days=5),
        closed_at=t0 + timedelta(days=6),
        updated_at=t0 + timedelta(days=6),
    )
    db_session.add_all([iss_bug, iss_unmapped])
    db_session.flush()

    pr_high = PullRequest(
        repository_id=repo.id,
        github_pr_id=2001,
        number=10,
        title="Fix parser crash",
        body="Fixes #1",
        state="closed",
        is_merged=True,
        labels=["bug"],
        created_at=t0 + timedelta(days=1),
        merged_at=t0 + timedelta(days=2),
        closed_at=t0 + timedelta(days=2),
        updated_at=t0 + timedelta(days=2),
        merge_commit_sha=c1.sha,
    )
    pr_unmerged = PullRequest(
        repository_id=repo.id,
        github_pr_id=2002,
        number=11,
        title="Attempted fix #1",
        body="Closes #1",
        state="closed",
        is_merged=False,
        labels=[],
        created_at=t0 + timedelta(days=1),
        merged_at=None,
        closed_at=t0 + timedelta(days=1),
        updated_at=t0 + timedelta(days=1),
    )
    pr_too_old = PullRequest(
        repository_id=repo.id,
        github_pr_id=2003,
        number=12,
        title="Historical refactor mentioning #1",
        body="Fixes #1",
        state="closed",
        is_merged=True,
        labels=[],
        created_at=t0 - timedelta(days=31),
        merged_at=t0 - timedelta(days=30),
        closed_at=t0 - timedelta(days=30),
        updated_at=t0 - timedelta(days=30),
        merge_commit_sha=c2.sha,
    )
    db_session.add_all([pr_high, pr_unmerged, pr_too_old])
    db_session.flush()
    db_session.add(PullRequestCommit(pr_id=pr_high.id, commit_sha=c1.sha, commit_id=c1.id))
    db_session.commit()

    engine = TraceabilityEngine(db=db_session)
    rep = engine.rebuild_traceability(repo)
    assert rep["summary"]["confidence_distribution"]["high"] == 1
    assert rep["summary"]["confidence_distribution"]["rejected"] == 2
    assert rep["summary"]["unmapped_bug_issues"] == 1

    hs = compute_maintenance_hotspots(db_session, repo)
    assert hs["indicator_type"] == "heuristic_historical_index"
    assert hs["hotspots"][0]["file_path"] == "src/parser.py"
    assert hs["hotspots"][0]["high_confidence_bug_fixes"] == 1


def test_phase2_api_endpoints_end_to_end(
    sample_git_repo: Path, tmp_path: Path, monkeypatch
) -> None:
    db_file = tmp_path / "phase2_api.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with TestingSession() as s:
        repo = Repository(
            owner="example",
            name="sample",
            full_name="example/sample",
            url="https://github.com/example/sample",
        )
        s.add(repo)
        s.flush()
        git_cli = LocalBareGitClient(tmp_path / "repos", sample_git_repo)
        commits = list(git_cli.iter_commits_numstat(sample_git_repo))
        first_commit = None
        for rc in commits:
            c = Commit(
                repository_id=repo.id,
                sha=rc.sha,
                authored_at=rc.authored_at,
                committed_at=rc.committed_at,
                message=rc.message,
                files_changed_count=len(rc.changes),
            )
            s.add(c)
            s.flush()
            if first_commit is None:
                first_commit = c
            for ch in rc.changes:
                s.add(
                    ChangedFile(
                        repository_id=repo.id,
                        commit_id=c.id,
                        file_path=ch.file_path,
                        change_type=ch.change_type,
                        additions=ch.additions,
                        deletions=ch.deletions,
                    )
                )
        assert first_commit is not None
        iss = Issue(
            repository_id=repo.id,
            github_issue_id=501,
            number=1,
            title="Bug in helpers",
            state="closed",
            labels=["bug"],
            created_at=first_commit.authored_at - timedelta(days=1),
            closed_at=first_commit.authored_at,
            updated_at=first_commit.authored_at,
        )
        s.add(iss)
        s.flush()
        pr = PullRequest(
            repository_id=repo.id,
            github_pr_id=601,
            number=9,
            title="Fix #1",
            body="Closes #1",
            state="closed",
            is_merged=True,
            labels=["bug"],
            created_at=first_commit.authored_at - timedelta(hours=4),
            merged_at=first_commit.authored_at,
            closed_at=first_commit.authored_at,
            updated_at=first_commit.authored_at,
            merge_commit_sha=first_commit.sha,
        )
        s.add(pr)
        s.commit()
        repo_id = repo.id

    def override_get_db():
        s = TestingSession()
        try:
            yield s
        finally:
            s.close()

    monkeypatch.setattr(
        "app.analysis.snapshot_service.GitRepoClient",
        lambda cache_dir: LocalBareGitClient(cache_dir, sample_git_repo),
    )
    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as client:
            sa_run = client.post(
                f"/api/v1/repositories/{repo_id}/static-analysis/run",
                json={"max_snapshots": 2},
            )
            assert sa_run.status_code == 200
            assert sa_run.json()["snapshots_processed"] == 2

            sa_get = client.get(f"/api/v1/repositories/{repo_id}/static-analysis")
            assert sa_get.status_code == 200
            assert len(sa_get.json()["latest_files"]) >= 2

            tr_build = client.post(f"/api/v1/repositories/{repo_id}/traceability/build")
            assert tr_build.status_code == 200
            links = tr_build.json()["links"]
            assert len(links) == 1
            assert links[0]["confidence"] == "high"

            audit = client.patch(
                f"/api/v1/traceability/links/{links[0]['id']}/audit",
                json={"audit_status": "confirmed", "audit_notes": "Verified in test"},
            )
            assert audit.status_code == 200
            assert audit.json()["audit_status"] == "confirmed"

            hs = client.get(f"/api/v1/repositories/{repo_id}/hotspots")
            assert hs.status_code == 200
            assert len(hs.json()["hotspots"]) >= 1
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
