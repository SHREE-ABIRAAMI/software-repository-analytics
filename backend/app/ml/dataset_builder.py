"""Leakage-free historical feature engineering and ML label construction."""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import (
    ChangedFile,
    Commit,
    FileSnapshotMetric,
    IssuePRLink,
    PullRequest,
    Repository,
)

FEATURE_COLUMNS: list[str] = [
    "changes_30d",
    "changes_90d",
    "changes_180d",
    "total_changes_to_date",
    "churn_90d",
    "churn_180d",
    "avg_churn_per_change_180d",
    "bug_fixes_90d",
    "bug_fixes_180d",
    "total_bug_fixes_to_date",
    "issue_linked_changes_180d",
    "contributors_180d",
    "top_contributor_share_180d",
    "days_since_last_change",
    "file_age_days",
    "relative_change_ratio_180d",
    "relative_churn_ratio_180d",
    "has_static_snapshot",
    "latest_sloc",
    "latest_cc_max",
    "latest_cc_avg",
    "latest_max_nesting",
    "latest_mi",
    "latest_import_count",
]


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


@dataclass
class RepoHistoryBundle:
    """In-memory indexed historical records for one repository."""

    repo: Repository
    commits_by_file: dict[str, list[tuple[datetime, int, int | None]]]
    bug_events_by_file: dict[str, list[tuple[datetime, str, int, int]]]
    issue_events_by_file: dict[str, list[datetime]]
    snapshots_by_file: dict[str, list[tuple[datetime, FileSnapshotMetric]]]
    first_commit_at: datetime | None
    observation_end_at: datetime | None


@dataclass
class DatasetBuildResult:
    """Constructed feature/label DataFrame plus feasibility and exclusion diagnostics."""

    dataframe: pd.DataFrame
    total_observations: int
    positive_observations: int
    negative_observations: int
    prediction_dates_used: list[str]
    incomplete_windows_excluded: int
    ambiguous_samples_excluded: int
    high_conf_bug_links: int
    medium_conf_bug_links: int
    notes: list[str] = field(default_factory=list)


def load_repo_history_bundle(db: Session, repo: Repository) -> RepoHistoryBundle:
    """Load and index repository commits, traced PR links, and static snapshots."""
    commits = {
        c.id: c
        for c in db.scalars(select(Commit).where(Commit.repository_id == repo.id)).all()
    }
    changed_rows = db.scalars(
        select(ChangedFile).where(ChangedFile.repository_id == repo.id)
    ).all()

    commits_by_file: dict[str, list[tuple[datetime, int, int | None]]] = defaultdict(list)
    commit_dates: list[datetime] = []
    for cf in changed_rows:
        if not cf.file_path.endswith(".py"):
            continue
        c = commits.get(cf.commit_id)
        if c is None or c.authored_at is None:
            continue
        dt = _utc(c.authored_at)
        assert dt is not None
        commit_dates.append(dt)
        churn = (cf.additions or 0) + (cf.deletions or 0)
        commits_by_file[cf.file_path].append((dt, churn, c.author_id))

    for events in commits_by_file.values():
        events.sort(key=lambda x: x[0])

    prs = {
        p.id: p
        for p in db.scalars(
            select(PullRequest).where(PullRequest.repository_id == repo.id)
        ).all()
    }
    links = db.scalars(
        select(IssuePRLink).where(
            IssuePRLink.repository_id == repo.id,
            IssuePRLink.audit_status != "rejected",
            IssuePRLink.confidence.in_(["high", "medium"]),
        )
    ).all()

    bug_events_by_file: dict[str, list[tuple[datetime, str, int, int]]] = defaultdict(list)
    issue_events_by_file: dict[str, list[datetime]] = defaultdict(list)
    pr_dates: list[datetime] = []

    for lnk in links:
        pr = prs.get(lnk.pr_id)
        if not pr or not pr.is_merged or not pr.merged_at:
            continue
        merged_dt = _utc(pr.merged_at)
        assert merged_dt is not None
        pr_dates.append(merged_dt)
        for fpath in lnk.modified_files or []:
            if not fpath.endswith(".py"):
                continue
            issue_events_by_file[fpath].append(merged_dt)
            if lnk.is_bug_issue:
                bug_events_by_file[fpath].append(
                    (merged_dt, lnk.confidence, lnk.issue_id, pr.number)
                )

    snapshots_by_file: dict[str, list[tuple[datetime, FileSnapshotMetric]]] = defaultdict(list)
    for sm in db.scalars(
        select(FileSnapshotMetric)
        .where(FileSnapshotMetric.repository_id == repo.id)
        .order_by(FileSnapshotMetric.snapshot_at.asc())
    ).all():
        dt = _utc(sm.snapshot_at)
        if dt:
            snapshots_by_file[sm.file_path].append((dt, sm))

    all_dates = commit_dates + pr_dates
    first_dt = min(all_dates) if all_dates else None
    end_dt = max(all_dates) if all_dates else None
    return RepoHistoryBundle(
        repo=repo,
        commits_by_file=commits_by_file,
        bug_events_by_file=bug_events_by_file,
        issue_events_by_file=issue_events_by_file,
        snapshots_by_file=snapshots_by_file,
        first_commit_at=first_dt,
        observation_end_at=end_dt,
    )


def compute_features_at_date(
    bundle: RepoHistoryBundle,
    as_of_date: datetime,
    feature_window_days: int = 180,
) -> list[dict[str, Any]]:
    """Compute leakage-free historical features for all files active <= as_of_date."""
    t_now = _utc(as_of_date)
    assert t_now is not None
    t_30 = t_now - timedelta(days=30)
    t_90 = t_now - timedelta(days=90)
    t_180 = t_now - timedelta(days=feature_window_days)

    # First pass: repository-wide 180d activity totals <= t_now for scale normalization
    repo_changes_180 = 0
    repo_churn_180 = 0
    per_file_raw: list[tuple[str, dict[str, Any]]] = []

    for fpath, events in bundle.commits_by_file.items():
        past = [ev for ev in events if ev[0] <= t_now]
        if not past:
            continue

        c_30 = sum(1 for dt, _, _ in past if dt >= t_30)
        c_90 = sum(1 for dt, _, _ in past if dt >= t_90)
        c_180 = sum(1 for dt, _, _ in past if dt >= t_180)
        ch_90 = sum(ch for dt, ch, _ in past if dt >= t_90)
        ch_180 = sum(ch for dt, ch, _ in past if dt >= t_180)

        repo_changes_180 += c_180
        repo_churn_180 += ch_180

        authors_180 = Counter(auth for dt, _, auth in past if dt >= t_180 and auth is not None)
        total_auth_180 = sum(authors_180.values())
        top_share = (
            round(authors_180.most_common(1)[0][1] / max(total_auth_180, 1), 4)
            if authors_180
            else 0.0
        )

        bug_past = [
            ev
            for ev in bundle.bug_events_by_file.get(fpath, [])
            if ev[0] <= t_now and ev[1] == "high"
        ]
        bug_90 = sum(1 for dt, _, _, _ in bug_past if dt >= t_90)
        bug_180 = sum(1 for dt, _, _, _ in bug_past if dt >= t_180)
        iss_180 = sum(
            1
            for dt in bundle.issue_events_by_file.get(fpath, [])
            if t_180 <= dt <= t_now
        )

        # Latest static snapshot strictly <= t_now
        snaps = [
            sm for sdt, sm in bundle.snapshots_by_file.get(fpath, []) if sdt <= t_now
        ]
        latest_snap = snaps[-1] if snaps else None

        days_since = max((t_now - past[-1][0]).total_seconds() / 86400.0, 0.0)
        age_days = max((t_now - past[0][0]).total_seconds() / 86400.0, 0.0)

        row = {
            "repository_id": bundle.repo.id,
            "repository_name": bundle.repo.full_name,
            "file_path": fpath,
            "prediction_date": t_now,
            "changes_30d": c_30,
            "changes_90d": c_90,
            "changes_180d": c_180,
            "total_changes_to_date": len(past),
            "churn_90d": ch_90,
            "churn_180d": ch_180,
            "avg_churn_per_change_180d": round(ch_180 / c_180, 2) if c_180 > 0 else 0.0,
            "bug_fixes_90d": bug_90,
            "bug_fixes_180d": bug_180,
            "total_bug_fixes_to_date": len(bug_past),
            "issue_linked_changes_180d": iss_180,
            "contributors_180d": len(authors_180),
            "top_contributor_share_180d": top_share,
            "days_since_last_change": round(days_since, 2),
            "file_age_days": round(age_days, 2),
            "has_static_snapshot": 1 if latest_snap is not None else 0,
            "latest_sloc": int(latest_snap.sloc) if latest_snap else 0,
            "latest_cc_max": float(latest_snap.cyclomatic_complexity_max) if latest_snap else 0.0,
            "latest_cc_avg": float(latest_snap.cyclomatic_complexity_avg) if latest_snap else 0.0,
            "latest_max_nesting": int(latest_snap.max_nesting_depth) if latest_snap else 0,
            "latest_mi": float(latest_snap.maintainability_index or 0.0) if latest_snap else 0.0,
            "latest_import_count": int(latest_snap.import_count) if latest_snap else 0,
        }
        per_file_raw.append((fpath, row))

    rows: list[dict[str, Any]] = []
    for _fpath, row in per_file_raw:
        row["relative_change_ratio_180d"] = (
            round(row["changes_180d"] / repo_changes_180, 6) if repo_changes_180 > 0 else 0.0
        )
        row["relative_churn_ratio_180d"] = (
            round(row["churn_180d"] / repo_churn_180, 6) if repo_churn_180 > 0 else 0.0
        )
        rows.append(row)
    return rows


def build_labeled_dataset(
    db: Session,
    repos: list[Repository],
    horizon_days: int = 90,
    feature_window_days: int = 180,
    step_days: int = 30,
) -> DatasetBuildResult:
    """Construct time-aware labeled dataset across one or more repositories."""
    all_rows: list[dict[str, Any]] = []
    used_dates: set[str] = set()
    incomplete_excluded = 0
    ambiguous_excluded = 0
    high_links = 0
    med_links = 0
    notes: list[str] = []

    for repo in repos:
        bundle = load_repo_history_bundle(db, repo)
        if not bundle.first_commit_at or not bundle.observation_end_at:
            notes.append(f"{repo.full_name}: no historical commits/PRs found.")
            continue

        repo_high = sum(
            1
            for evs in bundle.bug_events_by_file.values()
            for _, conf, _, _ in evs
            if conf == "high"
        )
        repo_med = sum(
            1
            for evs in bundle.bug_events_by_file.values()
            for _, conf, _, _ in evs
            if conf == "medium"
        )
        high_links += repo_high
        med_links += repo_med

        start_grid = bundle.first_commit_at + timedelta(days=90)
        latest_complete = bundle.observation_end_at - timedelta(days=horizon_days)
        if latest_complete < start_grid:
            notes.append(
                f"{repo.full_name}: history span shorter than 90d history + {horizon_days}d horizon."
            )
            continue

        # Generate prediction dates at step_days cadence; track incomplete tail windows
        t_cur = start_grid
        while t_cur <= bundle.observation_end_at:
            if t_cur > latest_complete:
                incomplete_excluded += 1
                t_cur += timedelta(days=step_days)
                continue

            horizon_end = t_cur + timedelta(days=horizon_days)
            feat_rows = compute_features_at_date(
                bundle, t_cur, feature_window_days=feature_window_days
            )
            if feat_rows:
                used_dates.add(t_cur.date().isoformat())

            for row in feat_rows:
                fpath = row["file_path"]
                future_bugs = [
                    ev
                    for ev in bundle.bug_events_by_file.get(fpath, [])
                    if t_cur < ev[0] <= horizon_end
                ]
                has_high = any(conf == "high" for _, conf, _, _ in future_bugs)
                has_med = any(conf == "medium" for _, conf, _, _ in future_bugs)

                if has_high:
                    row["target"] = 1
                    all_rows.append(row)
                elif has_med:
                    # Exclude ambiguous medium-only future mappings rather than forcing 0 or 1
                    ambiguous_excluded += 1
                else:
                    row["target"] = 0
                    all_rows.append(row)

            t_cur += timedelta(days=step_days)

    df = pd.DataFrame(all_rows)
    pos = int((df["target"] == 1).sum()) if not df.empty else 0
    neg = int((df["target"] == 0).sum()) if not df.empty else 0
    return DatasetBuildResult(
        dataframe=df,
        total_observations=len(df),
        positive_observations=pos,
        negative_observations=neg,
        prediction_dates_used=sorted(used_dates),
        incomplete_windows_excluded=incomplete_excluded,
        ambiguous_samples_excluded=ambiguous_excluded,
        high_conf_bug_links=high_links,
        medium_conf_bug_links=med_links,
        notes=notes,
    )
