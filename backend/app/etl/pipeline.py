"""End-to-end incremental ETL pipeline for repository ingestion."""

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.etl.normalizers import clean_text, extract_label_names, parse_utc_datetime
from app.ingestion.git_client import GitRepoClient, RawCommitRecord
from app.ingestion.github_client import GitHubClient, GitHubRateLimitError
from app.ingestion.url_validator import ParsedGitHubRepo
from app.models.entities import (
    ChangedFile,
    Commit,
    Contributor,
    DataQualityReport,
    IngestionJob,
    Issue,
    PullRequest,
    PullRequestCommit,
    Release,
    Repository,
)

logger = logging.getLogger(__name__)


@dataclass
class QualityCounters:
    """Tracks validation anomalies and deduplication during an ETL run."""

    commits_checked: int = 0
    issues_checked: int = 0
    prs_checked: int = 0
    releases_checked: int = 0
    missing_timestamps: int = 0
    missing_authors: int = 0
    duplicates_skipped: int = 0
    orphaned_references: int = 0
    prs_filtered_from_issues: int = 0
    warnings: list[str] = field(default_factory=list)


class RepositoryETLPipeline:
    """Orchestrates Extract -> Validate -> Clean -> Transform -> Integrate -> DQ -> Load."""

    def __init__(
        self,
        db: Session,
        github_client: GitHubClient | None = None,
        git_client: GitRepoClient | None = None,
    ) -> None:
        self.db = db
        self.settings = get_settings()
        self.github = github_client or GitHubClient()
        self.git = git_client or GitRepoClient(self.settings.repos_cache_dir)

    def upsert_repository_metadata(
        self, parsed: ParsedGitHubRepo, meta: dict[str, Any]
    ) -> Repository:
        """Create or update repository metadata from GitHub API payload."""
        full_name = meta.get("full_name") or parsed.full_name
        repo = self.db.scalar(select(Repository).where(Repository.full_name == full_name))
        license_info = meta.get("license") or {}
        if repo is None:
            repo = Repository(
                owner=parsed.owner,
                name=parsed.name,
                full_name=full_name,
                url=meta.get("html_url") or parsed.html_url,
            )
            self.db.add(repo)

        repo.description = clean_text(meta.get("description"))
        repo.default_branch = meta.get("default_branch") or "main"
        repo.primary_language = meta.get("language")
        repo.license_spdx = license_info.get("spdx_id")
        repo.stars_count = int(meta.get("stargazers_count") or 0)
        repo.forks_count = int(meta.get("forks_count") or 0)
        repo.open_issues_count = int(meta.get("open_issues_count") or 0)
        repo.size_kb = int(meta.get("size") or 0)
        repo.github_created_at = parse_utc_datetime(meta.get("created_at"))
        repo.github_pushed_at = parse_utc_datetime(meta.get("pushed_at"))
        self.db.flush()
        return repo

    def _get_or_create_github_contributor(
        self,
        repo_id: int,
        user_payload: dict[str, Any] | None,
        cache: dict[str, Contributor],
        dq: QualityCounters,
    ) -> Contributor | None:
        if not user_payload or not user_payload.get("id"):
            dq.missing_authors += 1
            return None
        gh_id = int(user_payload["id"])
        identity_key = f"gh:{gh_id}"
        if identity_key in cache:
            return cache[identity_key]

        contributor = self.db.scalar(
            select(Contributor).where(
                Contributor.repository_id == repo_id,
                Contributor.identity_key == identity_key,
            )
        )
        if contributor is None:
            contributor = Contributor(
                repository_id=repo_id,
                identity_key=identity_key,
                github_user_id=gh_id,
                login=user_payload.get("login"),
                avatar_url=user_payload.get("avatar_url"),
            )
            self.db.add(contributor)
            self.db.flush()
        else:
            contributor.login = user_payload.get("login") or contributor.login
            contributor.avatar_url = user_payload.get("avatar_url") or contributor.avatar_url

        cache[identity_key] = contributor
        return contributor

    def _get_or_create_git_contributor(
        self,
        repo_id: int,
        name: str,
        email_hash: str,
        cache: dict[str, Contributor],
        dq: QualityCounters,
    ) -> Contributor | None:
        if not email_hash:
            dq.missing_authors += 1
            return None
        identity_key = f"git:{email_hash}"
        if identity_key in cache:
            return cache[identity_key]

        contributor = self.db.scalar(
            select(Contributor).where(
                Contributor.repository_id == repo_id,
                Contributor.identity_key == identity_key,
            )
        )
        if contributor is None:
            contributor = Contributor(
                repository_id=repo_id,
                identity_key=identity_key,
                git_name=clean_text(name, 256),
                git_email_hash=email_hash,
            )
            self.db.add(contributor)
            self.db.flush()
        cache[identity_key] = contributor
        return contributor

    def _load_git_commits(
        self,
        repo: Repository,
        clone_url: str,
        contributor_cache: dict[str, Contributor],
        dq: QualityCounters,
    ) -> int:
        """Clone/fetch bare repo and incrementally load new commits and changed files."""
        repo_dir = self.git.sync_bare_repo(clone_url, repo.full_name)
        known_shas = set(
            self.db.scalars(select(Commit.sha).where(Commit.repository_id == repo.id)).all()
        )
        inserted = 0
        batch_counter = 0

        for raw in self.git.iter_commits_numstat(repo_dir, known_shas=known_shas):
            dq.commits_checked += 1
            if raw.sha in known_shas:
                dq.duplicates_skipped += 1
                continue
            known_shas.add(raw.sha)
            inserted += 1
            self._persist_raw_commit(repo.id, raw, contributor_cache, dq)
            batch_counter += 1
            if batch_counter >= 250:
                self.db.flush()
                batch_counter = 0

        self.db.flush()
        return inserted

    def _persist_raw_commit(
        self,
        repo_id: int,
        raw: RawCommitRecord,
        contributor_cache: dict[str, Contributor],
        dq: QualityCounters,
    ) -> Commit:
        author = self._get_or_create_git_contributor(
            repo_id, raw.author_name, raw.author_email_hash, contributor_cache, dq
        )
        total_ins = sum(c.additions or 0 for c in raw.changes)
        total_dels = sum(c.deletions or 0 for c in raw.changes)
        commit = Commit(
            repository_id=repo_id,
            sha=raw.sha,
            author_id=author.id if author else None,
            authored_at=raw.authored_at,
            committed_at=raw.committed_at,
            message=clean_text(raw.message) or "",
            files_changed_count=len(raw.changes),
            insertions=total_ins,
            deletions=total_dels,
            is_merge=raw.is_merge,
        )
        self.db.add(commit)
        self.db.flush()

        for ch in raw.changes:
            self.db.add(
                ChangedFile(
                    repository_id=repo_id,
                    commit_id=commit.id,
                    file_path=ch.file_path[:1024],
                    previous_path=ch.previous_path[:1024] if ch.previous_path else None,
                    change_type=ch.change_type,
                    additions=ch.additions,
                    deletions=ch.deletions,
                    is_binary=ch.is_binary,
                )
            )
        return commit

    async def _sync_issues(
        self,
        repo: Repository,
        contributor_cache: dict[str, Contributor],
        dq: QualityCounters,
        max_pages: int,
    ) -> int:
        etags = dict(repo.etag_state or {})
        params: dict[str, Any] = {"state": "all", "sort": "updated", "direction": "desc"}
        etag = etags.get("issues_etag")
        if repo.last_synced_at:
            params["since"] = repo.last_synced_at.isoformat()
            etag = None

        res = await self.github.fetch_paginated(
            f"/repos/{repo.full_name}/issues",
            params=params,
            etag=etag,
            max_pages=max_pages,
        )
        if res.not_modified:
            return 0
        if res.etag:
            etags["issues_etag"] = res.etag
            repo.etag_state = etags
        if res.truncated_by_cap:
            dq.warnings.append(
                f"Issues fetch capped at {max_pages} pages (100/page); historical issues may be incomplete."
            )

        existing_by_num = {
            row.number: row
            for row in self.db.scalars(select(Issue).where(Issue.repository_id == repo.id)).all()
        }
        upserted = 0
        for item in res.items:
            if "pull_request" in item:
                dq.prs_filtered_from_issues += 1
                continue
            dq.issues_checked += 1
            number = int(item["number"])
            created_at = parse_utc_datetime(item.get("created_at"))
            updated_at = parse_utc_datetime(item.get("updated_at")) or created_at
            if created_at is None or updated_at is None:
                dq.missing_timestamps += 1
                continue

            author = self._get_or_create_github_contributor(
                repo.id, item.get("user"), contributor_cache, dq
            )
            closed_at = parse_utc_datetime(item.get("closed_at"))
            labels = extract_label_names(item.get("labels"))
            issue = existing_by_num.get(number)
            if issue is None:
                issue = Issue(
                    repository_id=repo.id,
                    github_issue_id=int(item["id"]),
                    number=number,
                    title=clean_text(item.get("title")) or f"Issue #{number}",
                    body=clean_text(item.get("body")),
                    state=str(item.get("state") or "open"),
                    labels=labels,
                    author_id=author.id if author else None,
                    created_at=created_at,
                    closed_at=closed_at,
                    updated_at=updated_at,
                )
                self.db.add(issue)
                existing_by_num[number] = issue
            else:
                issue.title = clean_text(item.get("title")) or issue.title
                issue.body = clean_text(item.get("body"))
                issue.state = str(item.get("state") or issue.state)
                issue.labels = labels
                issue.closed_at = closed_at
                issue.updated_at = updated_at
            upserted += 1
        self.db.flush()
        return upserted

    async def _sync_pull_requests(
        self,
        repo: Repository,
        contributor_cache: dict[str, Contributor],
        dq: QualityCounters,
        max_pages: int,
    ) -> int:
        etags = dict(repo.etag_state or {})
        res = await self.github.fetch_paginated(
            f"/repos/{repo.full_name}/pulls",
            params={"state": "all", "sort": "updated", "direction": "desc"},
            etag=etags.get("pulls_etag"),
            max_pages=max_pages,
        )
        if res.not_modified:
            return 0
        if res.etag:
            etags["pulls_etag"] = res.etag
            repo.etag_state = etags
        if res.truncated_by_cap:
            dq.warnings.append(
                f"Pull requests fetch capped at {max_pages} pages (100/page); older PRs may be omitted."
            )

        existing_by_num = {
            row.number: row
            for row in self.db.scalars(
                select(PullRequest).where(PullRequest.repository_id == repo.id)
            ).all()
        }
        commit_id_by_sha = dict(
            self.db.execute(
                select(Commit.sha, Commit.id).where(Commit.repository_id == repo.id)
            ).all()
        )
        upserted = 0
        for item in res.items:
            dq.prs_checked += 1
            number = int(item["number"])
            created_at = parse_utc_datetime(item.get("created_at"))
            updated_at = parse_utc_datetime(item.get("updated_at")) or created_at
            if created_at is None or updated_at is None:
                dq.missing_timestamps += 1
                continue

            author = self._get_or_create_github_contributor(
                repo.id, item.get("user"), contributor_cache, dq
            )
            merged_at = parse_utc_datetime(item.get("merged_at"))
            closed_at = parse_utc_datetime(item.get("closed_at"))
            merge_sha = item.get("merge_commit_sha")
            labels = extract_label_names(item.get("labels"))

            pr = existing_by_num.get(number)
            if pr is None:
                pr = PullRequest(
                    repository_id=repo.id,
                    github_pr_id=int(item["id"]),
                    number=number,
                    title=clean_text(item.get("title")) or f"PR #{number}",
                    body=clean_text(item.get("body")),
                    state=str(item.get("state") or "open"),
                    is_merged=merged_at is not None,
                    labels=labels,
                    author_id=author.id if author else None,
                    created_at=created_at,
                    merged_at=merged_at,
                    closed_at=closed_at,
                    updated_at=updated_at,
                    merge_commit_sha=merge_sha,
                )
                self.db.add(pr)
                self.db.flush()
                existing_by_num[number] = pr
            else:
                pr.title = clean_text(item.get("title")) or pr.title
                pr.body = clean_text(item.get("body"))
                pr.state = str(item.get("state") or pr.state)
                pr.is_merged = merged_at is not None
                pr.labels = labels
                pr.merged_at = merged_at
                pr.closed_at = closed_at
                pr.updated_at = updated_at
                pr.merge_commit_sha = merge_sha

            # Unmerged PRs carry ephemeral GitHub test-merge SHAs that never land on default branch
            if merge_sha and pr.is_merged:
                existing_link = self.db.scalar(
                    select(PullRequestCommit).where(
                        PullRequestCommit.pr_id == pr.id,
                        PullRequestCommit.commit_sha == merge_sha,
                    )
                )
                commit_id = commit_id_by_sha.get(merge_sha)
                if commit_id is None:
                    dq.orphaned_references += 1
                if existing_link is None:
                    self.db.add(
                        PullRequestCommit(
                            pr_id=pr.id,
                            commit_sha=merge_sha,
                            commit_id=commit_id,
                        )
                    )
                elif existing_link.commit_id is None and commit_id is not None:
                    existing_link.commit_id = commit_id
            upserted += 1

        self.db.flush()
        return upserted

    async def _sync_releases(self, repo: Repository, dq: QualityCounters, max_pages: int) -> int:
        etags = dict(repo.etag_state or {})
        res = await self.github.fetch_paginated(
            f"/repos/{repo.full_name}/releases",
            etag=etags.get("releases_etag"),
            max_pages=min(max_pages, 5),
        )
        if res.not_modified:
            return 0
        if res.etag:
            etags["releases_etag"] = res.etag
            repo.etag_state = etags

        existing_tags = {
            row.tag_name: row
            for row in self.db.scalars(
                select(Release).where(Release.repository_id == repo.id)
            ).all()
        }
        upserted = 0
        for item in res.items:
            dq.releases_checked += 1
            tag = str(item.get("tag_name") or "").strip()
            created_at = parse_utc_datetime(item.get("created_at"))
            if not tag or created_at is None:
                dq.missing_timestamps += 1
                continue
            published_at = parse_utc_datetime(item.get("published_at"))
            rel = existing_tags.get(tag)
            if rel is None:
                rel = Release(
                    repository_id=repo.id,
                    github_release_id=int(item["id"]),
                    tag_name=tag,
                    name=clean_text(item.get("name"), 256),
                    published_at=published_at,
                    created_at=created_at,
                    is_prerelease=bool(item.get("prerelease")),
                    is_draft=bool(item.get("draft")),
                )
                self.db.add(rel)
                existing_tags[tag] = rel
            else:
                rel.name = clean_text(item.get("name"), 256)
                rel.published_at = published_at
                rel.is_prerelease = bool(item.get("prerelease"))
                rel.is_draft = bool(item.get("draft"))
            upserted += 1
        self.db.flush()
        return upserted

    def _save_quality_report(
        self, job: IngestionJob, repo: Repository, dq: QualityCounters, processed: dict[str, int]
    ) -> DataQualityReport:
        total = dq.commits_checked + dq.issues_checked + dq.prs_checked + dq.releases_checked
        issues_detected = dq.missing_timestamps + dq.missing_authors + dq.orphaned_references
        completeness_pct = (
            round(max(0.0, 1.0 - (issues_detected / max(total, 1))) * 100.0, 2)
            if total > 0
            else 100.0
        )
        report = DataQualityReport(
            ingestion_job_id=job.id,
            repository_id=repo.id,
            total_records=total,
            commits_checked=dq.commits_checked,
            issues_checked=dq.issues_checked,
            prs_checked=dq.prs_checked,
            missing_timestamps=dq.missing_timestamps,
            missing_authors=dq.missing_authors,
            duplicates_skipped=dq.duplicates_skipped,
            orphaned_references=dq.orphaned_references,
            prs_filtered_from_issues=dq.prs_filtered_from_issues,
            warnings=dq.warnings,
            summary={
                "completeness_pct": completeness_pct,
                "records_loaded": processed,
                "releases_checked": dq.releases_checked,
            },
        )
        self.db.add(report)
        self.db.flush()
        return report

    async def run_ingestion(
        self,
        parsed: ParsedGitHubRepo,
        repo_meta: dict[str, Any],
        job_id: int | None = None,
        max_pages: int | None = None,
    ) -> IngestionJob:
        """Execute full incremental ETL pipeline for a validated repository."""
        repo = self.upsert_repository_metadata(parsed, repo_meta)
        job = (
            self.db.get(IngestionJob, job_id)
            if job_id is not None
            else IngestionJob(repository_id=repo.id, status="running", stage="starting")
        )
        if job is None:
            job = IngestionJob(repository_id=repo.id, status="running", stage="starting")
        if job.id is None:
            self.db.add(job)
        job.status = "running"
        job.stage = "git_sync"
        self.db.commit()

        dq = QualityCounters()
        contributor_cache: dict[str, Contributor] = {}
        pages = max_pages or self.settings.github_max_pages_per_sync
        if not self.github.authenticated:
            pages = min(pages, 3)
            dq.warnings.append(
                "Unauthenticated GitHub API mode (60 req/hr): API pagination capped at 3 pages/endpoint; bare Git history remains complete."
            )

        processed = {"commits": 0, "issues": 0, "pull_requests": 0, "releases": 0}
        try:
            processed["commits"] = self._load_git_commits(
                repo, parsed.clone_url, contributor_cache, dq
            )
            job.stage = "github_issues"
            job.cursor_state = {"git_done": True}
            self.db.commit()

            processed["issues"] = await self._sync_issues(
                repo, contributor_cache, dq, max_pages=pages
            )
            job.stage = "github_prs"
            job.cursor_state = {"git_done": True, "issues_done": True}
            self.db.commit()

            processed["pull_requests"] = await self._sync_pull_requests(
                repo, contributor_cache, dq, max_pages=pages
            )
            job.stage = "github_releases"
            job.cursor_state = {"git_done": True, "issues_done": True, "prs_done": True}
            self.db.commit()

            processed["releases"] = await self._sync_releases(repo, dq, max_pages=pages)
            repo.last_synced_at = datetime.now(UTC)

            job.status = "completed"
            job.stage = "completed"
            job.finished_at = datetime.now(UTC)
            job.records_processed = processed
            job.cursor_state = {
                "git_done": True,
                "issues_done": True,
                "prs_done": True,
                "releases_done": True,
            }
            self._save_quality_report(job, repo, dq, processed)
            self.db.commit()
            return job
        except GitHubRateLimitError as exc:
            dq.warnings.append(str(exc))
            job.status = "partial"
            job.finished_at = datetime.now(UTC)
            job.records_processed = processed
            job.error_message = str(exc)
            self._save_quality_report(job, repo, dq, processed)
            self.db.commit()
            return job
        except Exception as exc:
            logger.exception("Ingestion failed for %s", repo.full_name)
            self.db.rollback()
            job = self.db.get(IngestionJob, job.id) or job
            job.status = "failed"
            job.finished_at = datetime.now(UTC)
            job.error_message = str(exc)
            job.records_processed = processed
            self.db.add(job)
            self.db.commit()
            return job
