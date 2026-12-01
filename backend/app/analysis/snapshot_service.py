"""Historical snapshot extraction and persistence for static code metrics."""

import logging
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis.static_analyzer import analyze_python_source
from app.core.config import get_settings
from app.ingestion.git_client import GitCommandError, GitRepoClient
from app.models.entities import Commit, FileSnapshotMetric, Repository

logger = logging.getLogger(__name__)


class SnapshotAnalysisService:
    """Extracts and caches static code metrics at historical commit snapshots."""

    def __init__(self, db: Session, git_client: GitRepoClient | None = None) -> None:
        self.db = db
        settings = get_settings()
        self.git = git_client or GitRepoClient(settings.repos_cache_dir)

    @staticmethod
    def _git_ls_python_files(repo_dir: Path, commit_sha: str) -> list[str]:
        proc = subprocess.run(
            ["git", "-C", str(repo_dir), "ls-tree", "-r", "--name-only", commit_sha],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0:
            raise GitCommandError(f"git ls-tree failed for {commit_sha}: {proc.stderr.strip()}")
        return [
            line.strip()
            for line in proc.stdout.splitlines()
            if line.strip().endswith(".py")
        ]

    @staticmethod
    def _git_show_file(repo_dir: Path, commit_sha: str, file_path: str) -> str | None:
        proc = subprocess.run(
            ["git", "-C", str(repo_dir), "show", f"{commit_sha}:{file_path}"],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0:
            return None
        return proc.stdout

    @staticmethod
    def _infer_internal_roots(py_files: list[str]) -> set[str]:
        roots: set[str] = set()
        for p in py_files:
            parts = p.split("/")
            if parts[0] == "src" and len(parts) > 2:
                roots.add(parts[1])
            elif len(parts) > 1 and parts[0] not in ("tests", "test", "docs", "scripts"):
                roots.add(parts[0])
        return roots

    def select_historical_commits(
        self, repo_id: int, max_snapshots: int = 6
    ) -> list[Commit]:
        """Select evenly spaced historical commits plus the latest commit."""
        commits = self.db.scalars(
            select(Commit)
            .where(Commit.repository_id == repo_id)
            .order_by(Commit.authored_at.asc())
        ).all()
        if not commits:
            return []
        if len(commits) <= max_snapshots:
            return list(commits)

        indices = sorted(
            {
                round(i * (len(commits) - 1) / (max_snapshots - 1))
                for i in range(max_snapshots)
            }
        )
        return [commits[idx] for idx in indices]

    def analyze_commit_snapshot(
        self,
        repo: Repository,
        commit: Commit,
        repo_dir: Path,
        max_files: int = 200,
    ) -> dict[str, int]:
        """Analyze all Python files (up to max_files) at one historical commit SHA."""
        py_files = self._git_ls_python_files(repo_dir, commit.sha)[:max_files]
        existing_paths = set(
            self.db.scalars(
                select(FileSnapshotMetric.file_path).where(
                    FileSnapshotMetric.repository_id == repo.id,
                    FileSnapshotMetric.commit_sha == commit.sha,
                )
            ).all()
        )
        internal_roots = self._infer_internal_roots(py_files)
        created = 0
        cached = 0
        fallback = 0

        snapshot_ts = commit.authored_at
        if snapshot_ts.tzinfo is None:
            snapshot_ts = snapshot_ts.replace(tzinfo=UTC)

        for path in py_files:
            if path in existing_paths:
                cached += 1
                continue
            code = self._git_show_file(repo_dir, commit.sha, path)
            if code is None:
                continue
            res = analyze_python_source(code, internal_roots=internal_roots)
            if res.parse_status == "fallback":
                fallback += 1

            self.db.add(
                FileSnapshotMetric(
                    repository_id=repo.id,
                    commit_id=commit.id,
                    commit_sha=commit.sha,
                    snapshot_at=snapshot_ts,
                    file_path=path[:1024],
                    analysis_tool=res.analysis_tool,
                    parse_status=res.parse_status,
                    analyzed_at=datetime.now(UTC),
                    loc=res.loc,
                    sloc=res.sloc,
                    comments=res.comments,
                    cyclomatic_complexity_avg=res.cyclomatic_complexity_avg,
                    cyclomatic_complexity_max=res.cyclomatic_complexity_max,
                    cyclomatic_complexity_total=res.cyclomatic_complexity_total,
                    maintainability_index=res.maintainability_index,
                    function_count=res.function_count,
                    class_count=res.class_count,
                    max_function_loc=res.max_function_loc,
                    avg_function_loc=res.avg_function_loc,
                    max_class_loc=res.max_class_loc,
                    max_nesting_depth=res.max_nesting_depth,
                    import_count=res.import_count,
                    internal_import_count=res.internal_import_count,
                    duplication_indicator=res.duplication_indicator,
                    metrics_detail=res.metrics_detail,
                )
            )
            created += 1

        self.db.flush()
        return {"analyzed": created, "cached": cached, "fallback": fallback}

    def run_historical_snapshots(
        self,
        repo: Repository,
        max_snapshots: int = 5,
        commit_sha: str | None = None,
    ) -> dict[str, Any]:
        """Run static analysis across selected historical snapshots (or a single SHA)."""
        repo_dir = self.git.sync_bare_repo(
            f"https://github.com/{repo.full_name}.git", repo.full_name
        )
        if commit_sha:
            commit = self.db.scalar(
                select(Commit).where(
                    Commit.repository_id == repo.id, Commit.sha == commit_sha
                )
            )
            if commit is None:
                raise ValueError(f"Commit SHA '{commit_sha}' not found for {repo.full_name}.")
            commits = [commit]
        else:
            commits = self.select_historical_commits(repo.id, max_snapshots=max_snapshots)

        total_analyzed = 0
        total_cached = 0
        total_fallback = 0
        snapshots_done = []

        for commit in commits:
            stats = self.analyze_commit_snapshot(repo, commit, repo_dir)
            total_analyzed += stats["analyzed"]
            total_cached += stats["cached"]
            total_fallback += stats["fallback"]
            snapshots_done.append(
                {
                    "commit_sha": commit.sha,
                    "snapshot_at": commit.authored_at.isoformat(),
                    **stats,
                }
            )

        self.db.commit()
        return {
            "repository_id": repo.id,
            "snapshots_processed": len(snapshots_done),
            "files_analyzed": total_analyzed,
            "files_cached": total_cached,
            "fallback_parses": total_fallback,
            "snapshots": snapshots_done,
        }
