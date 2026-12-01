"""Relational database ORM models for Phase 1 repository analytics."""

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def utc_now() -> datetime:
    """Return timezone-aware UTC datetime."""
    return datetime.now(UTC)


class Repository(Base):
    """Tracked public GitHub repository metadata and sync state."""

    __tablename__ = "repositories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner: Mapped[str] = mapped_column(String(128), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    full_name: Mapped[str] = mapped_column(String(256), nullable=False, unique=True, index=True)
    url: Mapped[str] = mapped_column(String(512), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    default_branch: Mapped[str] = mapped_column(String(128), nullable=False, default="main")
    primary_language: Mapped[str | None] = mapped_column(String(64), nullable=True)
    license_spdx: Mapped[str | None] = mapped_column(String(64), nullable=True)
    stars_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    forks_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    open_issues_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    size_kb: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    github_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    github_pushed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    etag_state: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    contributors: Mapped[list["Contributor"]] = relationship(
        back_populates="repository", cascade="all, delete-orphan"
    )
    commits: Mapped[list["Commit"]] = relationship(
        back_populates="repository", cascade="all, delete-orphan"
    )
    issues: Mapped[list["Issue"]] = relationship(
        back_populates="repository", cascade="all, delete-orphan"
    )
    pull_requests: Mapped[list["PullRequest"]] = relationship(
        back_populates="repository", cascade="all, delete-orphan"
    )
    releases: Mapped[list["Release"]] = relationship(
        back_populates="repository", cascade="all, delete-orphan"
    )
    ingestion_jobs: Mapped[list["IngestionJob"]] = relationship(
        back_populates="repository", cascade="all, delete-orphan"
    )
    quality_reports: Mapped[list["DataQualityReport"]] = relationship(
        back_populates="repository", cascade="all, delete-orphan"
    )


class Contributor(Base):
    """Normalized contributor identity across GitHub API and local Git history."""

    __tablename__ = "contributors"
    __table_args__ = (
        UniqueConstraint("repository_id", "identity_key", name="uq_contributor_repo_identity"),
        Index("ix_contributor_repo_login", "repository_id", "login"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    repository_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    identity_key: Mapped[str] = mapped_column(String(256), nullable=False)
    github_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    login: Mapped[str | None] = mapped_column(String(128), nullable=True)
    git_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    git_email_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)

    repository: Mapped["Repository"] = relationship(back_populates="contributors")


class Commit(Base):
    """Git commit record extracted from bare repository history."""

    __tablename__ = "commits"
    __table_args__ = (
        UniqueConstraint("repository_id", "sha", name="uq_commit_repo_sha"),
        Index("ix_commit_repo_authored", "repository_id", "authored_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    repository_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    sha: Mapped[str] = mapped_column(String(40), nullable=False)
    author_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("contributors.id", ondelete="SET NULL"), nullable=True
    )
    authored_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    committed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    files_changed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    insertions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    deletions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_merge: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    repository: Mapped["Repository"] = relationship(back_populates="commits")
    changed_files: Mapped[list["ChangedFile"]] = relationship(
        back_populates="commit", cascade="all, delete-orphan"
    )


class ChangedFile(Base):
    """Per-commit file modification metrics from git numstat."""

    __tablename__ = "changed_files"
    __table_args__ = (
        Index("ix_changed_file_repo_path", "repository_id", "file_path"),
        Index("ix_changed_file_commit", "commit_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    repository_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    commit_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("commits.id", ondelete="CASCADE"), nullable=False
    )
    file_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    previous_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    change_type: Mapped[str] = mapped_column(String(4), nullable=False, default="M")
    additions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    deletions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_binary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    commit: Mapped["Commit"] = relationship(back_populates="changed_files")


class Issue(Base):
    """GitHub Issue record (strictly separated from Pull Requests)."""

    __tablename__ = "issues"
    __table_args__ = (
        UniqueConstraint("repository_id", "number", name="uq_issue_repo_number"),
        Index("ix_issue_repo_created", "repository_id", "created_at"),
        Index("ix_issue_repo_state", "repository_id", "state"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    repository_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    github_issue_id: Mapped[int] = mapped_column(Integer, nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    labels: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    author_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("contributors.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    repository: Mapped["Repository"] = relationship(back_populates="issues")


class PullRequest(Base):
    """GitHub Pull Request record."""

    __tablename__ = "pull_requests"
    __table_args__ = (
        UniqueConstraint("repository_id", "number", name="uq_pr_repo_number"),
        Index("ix_pr_repo_created", "repository_id", "created_at"),
        Index("ix_pr_repo_state", "repository_id", "state"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    repository_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    github_pr_id: Mapped[int] = mapped_column(Integer, nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    is_merged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    labels: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    author_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("contributors.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    merged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    merge_commit_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    additions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    deletions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    changed_files_count: Mapped[int | None] = mapped_column(Integer, nullable=True)

    repository: Mapped["Repository"] = relationship(back_populates="pull_requests")
    pr_commits: Mapped[list["PullRequestCommit"]] = relationship(
        back_populates="pull_request", cascade="all, delete-orphan"
    )


class PullRequestCommit(Base):
    """Association between Pull Requests and Commit SHAs."""

    __tablename__ = "pull_request_commits"

    pr_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("pull_requests.id", ondelete="CASCADE"), primary_key=True
    )
    commit_sha: Mapped[str] = mapped_column(String(40), primary_key=True)
    commit_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("commits.id", ondelete="SET NULL"), nullable=True
    )

    pull_request: Mapped["PullRequest"] = relationship(back_populates="pr_commits")


class Release(Base):
    """GitHub Release metadata."""

    __tablename__ = "releases"
    __table_args__ = (
        UniqueConstraint("repository_id", "tag_name", name="uq_release_repo_tag"),
        Index("ix_release_repo_published", "repository_id", "published_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    repository_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    github_release_id: Mapped[int] = mapped_column(Integer, nullable=False)
    tag_name: Mapped[str] = mapped_column(String(128), nullable=False)
    name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    is_prerelease: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_draft: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    repository: Mapped["Repository"] = relationship(back_populates="releases")


class IngestionJob(Base):
    """Pipeline execution log & resumable cursor state."""

    __tablename__ = "ingestion_jobs"
    __table_args__ = (Index("ix_job_repo_started", "repository_id", "started_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    repository_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    stage: Mapped[str] = mapped_column(String(64), nullable=False, default="initialized")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cursor_state: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    records_processed: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    repository: Mapped["Repository"] = relationship(back_populates="ingestion_jobs")
    quality_reports: Mapped[list["DataQualityReport"]] = relationship(
        back_populates="ingestion_job", cascade="all, delete-orphan"
    )


class DataQualityReport(Base):
    """Data validation & completeness audit generated per ETL run."""

    __tablename__ = "data_quality_reports"
    __table_args__ = (Index("ix_dq_repo_checked", "repository_id", "checked_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ingestion_job_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("ingestion_jobs.id", ondelete="CASCADE"), nullable=False
    )
    repository_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    total_records: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    commits_checked: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    issues_checked: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    prs_checked: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    missing_timestamps: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    missing_authors: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duplicates_skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    orphaned_references: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    prs_filtered_from_issues: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    warnings: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    summary: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    repository: Mapped["Repository"] = relationship(back_populates="quality_reports")
    ingestion_job: Mapped["IngestionJob"] = relationship(back_populates="quality_reports")


class FileSnapshotMetric(Base):
    """Historical static-code metrics extracted at a specific commit snapshot."""

    __tablename__ = "file_snapshot_metrics"
    __table_args__ = (
        UniqueConstraint("repository_id", "commit_sha", "file_path", name="uq_snapshot_repo_sha_path"),
        Index("ix_snapshot_repo_time", "repository_id", "snapshot_at"),
        Index("ix_snapshot_repo_path", "repository_id", "file_path"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    repository_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    commit_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("commits.id", ondelete="SET NULL"), nullable=True
    )
    commit_sha: Mapped[str] = mapped_column(String(40), nullable=False)
    snapshot_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    file_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    analysis_tool: Mapped[str] = mapped_column(String(64), nullable=False, default="radon+ast")
    parse_status: Mapped[str] = mapped_column(String(32), nullable=False, default="ok")
    analyzed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)

    loc: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sloc: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    comments: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cyclomatic_complexity_avg: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    cyclomatic_complexity_max: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    cyclomatic_complexity_total: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    maintainability_index: Mapped[float | None] = mapped_column(Float, nullable=True)
    function_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    class_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_function_loc: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    avg_function_loc: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    max_class_loc: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_nesting_depth: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    import_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    internal_import_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duplication_indicator: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    metrics_detail: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class IssuePRLink(Base):
    """Evidence-backed and confidence-scored linkage between an Issue and a Pull Request."""

    __tablename__ = "issue_pr_links"
    __table_args__ = (
        UniqueConstraint("repository_id", "issue_id", "pr_id", name="uq_issue_pr_link"),
        Index("ix_issue_pr_repo_conf", "repository_id", "confidence"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    repository_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    issue_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("issues.id", ondelete="CASCADE"), nullable=False
    )
    pr_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("pull_requests.id", ondelete="CASCADE"), nullable=False
    )
    is_bug_issue: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    confidence: Mapped[str] = mapped_column(String(16), nullable=False)
    evidence: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    modified_files: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    acceptance_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    audit_status: Mapped[str] = mapped_column(String(24), nullable=False, default="unreviewed")
    audit_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class IssueCommitLink(Base):
    """Direct commit-message reference linkage (medium/low confidence fallback)."""

    __tablename__ = "issue_commit_links"
    __table_args__ = (
        UniqueConstraint("repository_id", "issue_id", "commit_id", name="uq_issue_commit_link"),
        Index("ix_issue_commit_repo_conf", "repository_id", "confidence"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    repository_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    issue_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("issues.id", ondelete="CASCADE"), nullable=False
    )
    commit_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("commits.id", ondelete="CASCADE"), nullable=False
    )
    is_bug_issue: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    confidence: Mapped[str] = mapped_column(String(16), nullable=False)
    evidence: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    modified_files: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    acceptance_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class MLModelVersion(Base):
    """Trained predictive maintenance ML model artifact and temporal evaluation metrics."""

    __tablename__ = "ml_model_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version_tag: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    algorithm: Mapped[str] = mapped_column(String(64), nullable=False)
    prediction_horizon_days: Mapped[int] = mapped_column(Integer, nullable=False, default=90)
    feature_window_days: Mapped[int] = mapped_column(Integer, nullable=False, default=180)
    feature_names: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    training_repo_ids: Mapped[list[int]] = mapped_column(JSON, nullable=False, default=list)
    train_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    val_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    test_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    positive_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    validation_metrics: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    test_metrics: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    artifact_path: Mapped[str] = mapped_column(String(512), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class ModulePrediction(Base):
    """File/module-level future bug-maintenance prediction with historical evidence."""

    __tablename__ = "module_predictions"
    __table_args__ = (
        Index("ix_mod_pred_repo_date", "repository_id", "prediction_date"),
        Index("ix_mod_pred_repo_path", "repository_id", "file_path"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    repository_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    model_version_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("ml_model_versions.id", ondelete="CASCADE"), nullable=False
    )
    file_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    prediction_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    horizon_days: Mapped[int] = mapped_column(Integer, nullable=False, default=90)
    risk_probability: Mapped[float] = mapped_column(Float, nullable=False)
    risk_tier: Mapped[str] = mapped_column(String(16), nullable=False)
    feature_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    evidence: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    shap_explanations: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class RepositoryRiskAssessment(Base):
    """Aggregated repository-level maintenance risk assessment."""

    __tablename__ = "repository_risk_assessments"
    __table_args__ = (Index("ix_repo_risk_repo_time", "repository_id", "assessed_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    repository_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    model_version_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("ml_model_versions.id", ondelete="CASCADE"), nullable=False
    )
    assessed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    horizon_days: Mapped[int] = mapped_column(Integer, nullable=False, default=90)
    overall_risk_tier: Mapped[str] = mapped_column(String(16), nullable=False)
    composite_score: Mapped[float] = mapped_column(Float, nullable=False)
    high_risk_modules: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    medium_risk_modules: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    low_risk_modules: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    indicators: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    justification: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)


class AnomalyEvent(Base):
    """Detected unusual repository development activity (separate from ML predictions)."""

    __tablename__ = "anomaly_events"
    __table_args__ = (Index("ix_anomaly_repo_period", "repository_id", "period_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    repository_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    period_key: Mapped[str] = mapped_column(String(32), nullable=False)
    detector_method: Mapped[str] = mapped_column(String(64), nullable=False)
    metric_name: Mapped[str] = mapped_column(String(64), nullable=False)
    observed_value: Mapped[float] = mapped_column(Float, nullable=False)
    baseline_median: Mapped[float] = mapped_column(Float, nullable=False)
    anomaly_score: Mapped[float] = mapped_column(Float, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class ExperimentRun(Base):
    """Lightweight SQL-backed ML experiment tracking record (zero-daemon alternative to MLflow server)."""

    __tablename__ = "experiment_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_name: Mapped[str] = mapped_column(String(128), nullable=False)
    model_version_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("ml_model_versions.id", ondelete="SET NULL"), nullable=True
    )
    validation_strategy: Mapped[str] = mapped_column(String(64), nullable=False)
    dataset_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    feature_definitions: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    hyperparameters: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    metrics: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    duration_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class CrossRepoEvaluation(Base):
    """Leave-one-repository-out cross-project generalization evaluation results."""

    __tablename__ = "cross_repo_evaluations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_group_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    train_repo_ids: Mapped[list[int]] = mapped_column(JSON, nullable=False, default=list)
    test_repo_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    algorithm: Mapped[str] = mapped_column(String(64), nullable=False)
    observations_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    positive_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    test_metrics: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class TemporalOutcomeEvaluation(Base):
    """Post-window outcome tracking comparing historical predictions against real outcomes."""

    __tablename__ = "temporal_outcome_evaluations"
    __table_args__ = (Index("ix_temp_eval_repo_date", "repository_id", "prediction_date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    repository_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    model_version_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("ml_model_versions.id", ondelete="CASCADE"), nullable=False
    )
    module_prediction_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("module_predictions.id", ondelete="SET NULL"), nullable=True
    )
    file_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    prediction_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    horizon_days: Mapped[int] = mapped_column(Integer, nullable=False, default=90)
    predicted_prob: Mapped[float] = mapped_column(Float, nullable=False)
    predicted_tier: Mapped[str] = mapped_column(String(16), nullable=False)
    evaluation_status: Mapped[str] = mapped_column(String(32), nullable=False)
    actual_outcome: Mapped[int | None] = mapped_column(Integer, nullable=True)
    correct: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    linked_bug_issues: Mapped[list[int]] = mapped_column(JSON, nullable=False, default=list)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class DriftMonitoringReport(Base):
    """Feature distribution drift, prediction shift, and performance monitoring report."""

    __tablename__ = "drift_monitoring_reports"
    __table_args__ = (Index("ix_drift_repo_time", "repository_id", "checked_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    repository_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    model_version_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("ml_model_versions.id", ondelete="SET NULL"), nullable=True
    )
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    overall_status: Mapped[str] = mapped_column(String(24), nullable=False)
    drifted_features_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    feature_drift: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    prediction_drift: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    data_quality_delta: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    alerts: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
