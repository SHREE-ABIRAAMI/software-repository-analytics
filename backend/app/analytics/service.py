"""Database-backed repository health analytics and normalized comparison calculations."""

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import (
    Commit,
    Contributor,
    Issue,
    PullRequest,
    Release,
    Repository,
)

BUG_LABEL_KEYWORDS = ("bug", "defect", "regression")


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _is_bug_issue(labels: list[str] | None) -> bool:
    if not labels:
        return False
    return any(any(kw in lbl.lower() for kw in BUG_LABEL_KEYWORDS) for lbl in labels)


def _percentile_stats(values: list[float]) -> tuple[float | None, float | None]:
    if not values:
        return None, None
    arr = np.asarray(values, dtype=float)
    return round(float(np.median(arr)), 2), round(float(np.percentile(arr, 90)), 2)


def _gini(counts: list[int]) -> float:
    """Compute Gini coefficient in [0, 1] for contributor commit concentration."""
    positives = sorted(c for c in counts if c > 0)
    n = len(positives)
    if n <= 1:
        return 0.0
    total = sum(positives)
    if total == 0:
        return 0.0
    weighted = sum((idx + 1) * val for idx, val in enumerate(positives))
    return round((2.0 * weighted) / (n * total) - (n + 1) / n, 4)


def compute_repository_analytics(db: Session, repo: Repository) -> dict[str, Any]:
    """Compute complete repository health analytics from stored records."""
    commits = db.scalars(
        select(Commit).where(Commit.repository_id == repo.id).order_by(Commit.authored_at.asc())
    ).all()
    issues = db.scalars(select(Issue).where(Issue.repository_id == repo.id)).all()
    prs = db.scalars(select(PullRequest).where(PullRequest.repository_id == repo.id)).all()
    releases = db.scalars(
        select(Release)
        .where(Release.repository_id == repo.id)
        .order_by(Release.published_at.asc(), Release.created_at.asc())
    ).all()
    contributors = {
        c.id: c
        for c in db.scalars(select(Contributor).where(Contributor.repository_id == repo.id)).all()
    }

    now = datetime.now(UTC)
    commit_dates = [_ensure_utc(c.authored_at) for c in commits if c.authored_at]
    first_commit_at = min(commit_dates) if commit_dates else _ensure_utc(repo.github_created_at)
    last_commit_at = max(commit_dates) if commit_dates else _ensure_utc(repo.github_pushed_at)

    if first_commit_at and last_commit_at:
        span_days = max((last_commit_at - first_commit_at).total_seconds() / 86400.0, 1.0)
    else:
        span_days = 1.0
    active_months = max(round(span_days / 30.4375, 2), 1.0)
    active_years = max(span_days / 365.25, 1.0 / 12.0)

    # Monthly trend buckets
    monthly: dict[str, dict[str, int]] = defaultdict(
        lambda: {
            "commits": 0,
            "insertions": 0,
            "deletions": 0,
            "issues_opened": 0,
            "issues_closed": 0,
            "bug_issues_opened": 0,
            "prs_opened": 0,
            "prs_merged": 0,
            "releases": 0,
        }
    )

    author_commits: Counter[int] = Counter()
    author_churn: Counter[int] = Counter()
    total_insertions = 0
    total_deletions = 0

    recent_cutoff = (last_commit_at or now) - timedelta(days=90)
    prior_cutoff = recent_cutoff - timedelta(days=90)
    recent_commits_90d = 0
    prior_commits_90d = 0

    for c in commits:
        dt = _ensure_utc(c.authored_at)
        total_insertions += c.insertions
        total_deletions += c.deletions
        if c.author_id is not None:
            author_commits[c.author_id] += 1
            author_churn[c.author_id] += c.insertions + c.deletions
        if dt:
            month_key = dt.strftime("%Y-%m")
            monthly[month_key]["commits"] += 1
            monthly[month_key]["insertions"] += c.insertions
            monthly[month_key]["deletions"] += c.deletions
            if dt >= recent_cutoff:
                recent_commits_90d += 1
            elif dt >= prior_cutoff:
                prior_commits_90d += 1

    # Issue analytics
    open_issues = 0
    closed_issues = 0
    bug_issues_total = 0
    issue_res_hours: list[float] = []
    label_counts: Counter[str] = Counter()
    for iss in issues:
        if iss.state == "open":
            open_issues += 1
        else:
            closed_issues += 1
        is_bug = _is_bug_issue(iss.labels)
        if is_bug:
            bug_issues_total += 1
        for lbl in iss.labels or []:
            label_counts[lbl] += 1

        created = _ensure_utc(iss.created_at)
        closed = _ensure_utc(iss.closed_at)
        if created:
            mk = created.strftime("%Y-%m")
            monthly[mk]["issues_opened"] += 1
            if is_bug:
                monthly[mk]["bug_issues_opened"] += 1
        if closed:
            monthly[closed.strftime("%Y-%m")]["issues_closed"] += 1
            if created and closed >= created:
                issue_res_hours.append((closed - created).total_seconds() / 3600.0)

    median_issue_h, p90_issue_h = _percentile_stats(issue_res_hours)
    issue_closure_rate = (
        round((closed_issues / len(issues)) * 100.0, 2) if issues else None
    )

    # Pull Request analytics
    open_prs = 0
    merged_prs = 0
    closed_unmerged_prs = 0
    pr_merge_hours: list[float] = []
    for pr in prs:
        if pr.state == "open":
            open_prs += 1
        elif pr.is_merged:
            merged_prs += 1
        else:
            closed_unmerged_prs += 1

        created = _ensure_utc(pr.created_at)
        merged = _ensure_utc(pr.merged_at)
        if created:
            monthly[created.strftime("%Y-%m")]["prs_opened"] += 1
        if merged:
            monthly[merged.strftime("%Y-%m")]["prs_merged"] += 1
            if created and merged >= created:
                pr_merge_hours.append((merged - created).total_seconds() / 3600.0)

    median_pr_h, p90_pr_h = _percentile_stats(pr_merge_hours)
    closed_total_prs = merged_prs + closed_unmerged_prs
    pr_merge_rate = (
        round((merged_prs / closed_total_prs) * 100.0, 2) if closed_total_prs else None
    )

    # Release analytics
    published_dates: list[datetime] = []
    release_items: list[dict[str, Any]] = []
    for rel in releases:
        if rel.is_draft:
            continue
        pub = _ensure_utc(rel.published_at) or _ensure_utc(rel.created_at)
        if pub:
            published_dates.append(pub)
            monthly[pub.strftime("%Y-%m")]["releases"] += 1
        release_items.append(
            {
                "tag_name": rel.tag_name,
                "name": rel.name or rel.tag_name,
                "published_at": pub.isoformat() if pub else None,
                "is_prerelease": rel.is_prerelease,
            }
        )

    published_dates.sort()
    release_gaps_days = [
        (published_dates[i] - published_dates[i - 1]).total_seconds() / 86400.0
        for i in range(1, len(published_dates))
    ]
    median_release_gap_days, _ = _percentile_stats(release_gaps_days)

    # Contributor distribution & concentration
    commit_counts_sorted = sorted(author_commits.values(), reverse=True)
    total_commit_count = len(commits)
    top_1_share = (
        round((commit_counts_sorted[0] / total_commit_count) * 100.0, 2)
        if commit_counts_sorted and total_commit_count
        else 0.0
    )
    top_3_share = (
        round((sum(commit_counts_sorted[:3]) / total_commit_count) * 100.0, 2)
        if commit_counts_sorted and total_commit_count
        else 0.0
    )
    top_contributors = []
    for cid, cnt in author_commits.most_common(15):
        c_obj = contributors.get(cid)
        label = (
            (c_obj.login or c_obj.git_name or c_obj.identity_key)
            if c_obj
            else f"contributor-{cid}"
        )
        top_contributors.append(
            {
                "contributor_id": cid,
                "name": label,
                "commits": cnt,
                "share_pct": round((cnt / max(total_commit_count, 1)) * 100.0, 2),
                "churn": author_churn[cid],
            }
        )

    monthly_series = [
        {"month": mk, **monthly[mk]} for mk in sorted(monthly.keys())
    ]

    commit_trend_pct = (
        round(((recent_commits_90d - prior_commits_90d) / prior_commits_90d) * 100.0, 2)
        if prior_commits_90d > 0
        else None
    )

    return {
        "repository": {
            "id": repo.id,
            "full_name": repo.full_name,
            "url": repo.url,
            "primary_language": repo.primary_language,
            "license_spdx": repo.license_spdx,
            "stars_count": repo.stars_count,
            "forks_count": repo.forks_count,
            "last_synced_at": repo.last_synced_at.isoformat() if repo.last_synced_at else None,
        },
        "overview": {
            "total_commits": total_commit_count,
            "total_insertions": total_insertions,
            "total_deletions": total_deletions,
            "total_churn": total_insertions + total_deletions,
            "active_months": active_months,
            "active_commit_contributors": len(author_commits),
            "total_stored_contributors": len(contributors),
            "total_issues": len(issues),
            "total_pull_requests": len(prs),
            "total_releases": len(release_items),
            "recent_commits_90d": recent_commits_90d,
            "prior_commits_90d": prior_commits_90d,
            "commit_trend_90d_pct": commit_trend_pct,
        },
        "issue_analytics": {
            "open_issues": open_issues,
            "closed_issues": closed_issues,
            "bug_labeled_issues": bug_issues_total,
            "closure_rate_pct": issue_closure_rate,
            "median_resolution_hours": median_issue_h,
            "p90_resolution_hours": p90_issue_h,
            "top_labels": [
                {"label": k, "count": v} for k, v in label_counts.most_common(10)
            ],
        },
        "pull_request_analytics": {
            "open_backlog": open_prs,
            "merged_prs": merged_prs,
            "closed_unmerged_prs": closed_unmerged_prs,
            "merge_rate_pct": pr_merge_rate,
            "median_merge_hours": median_pr_h,
            "p90_merge_hours": p90_pr_h,
        },
        "release_analytics": {
            "total_releases": len(release_items),
            "releases_per_year": round(len(release_items) / active_years, 2),
            "median_days_between_releases": median_release_gap_days,
            "recent_releases": list(reversed(release_items[-10:])),
        },
        "contributor_analytics": {
            "active_commit_authors": len(author_commits),
            "top_1_share_pct": top_1_share,
            "top_3_share_pct": top_3_share,
            "gini_coefficient": _gini(commit_counts_sorted),
            "top_contributors": top_contributors,
        },
        "monthly_trends": monthly_series,
    }


def compare_repositories(db: Session, repos: list[Repository]) -> dict[str, Any]:
    """Compare multiple repositories using both raw totals and scale-normalized indicators."""
    items = []
    for repo in repos:
        data = compute_repository_analytics(db, repo)
        ov = data["overview"]
        iss = data["issue_analytics"]
        pr = data["pull_request_analytics"]
        rel = data["release_analytics"]
        contrib = data["contributor_analytics"]

        months = max(ov["active_months"], 1.0)
        authors = max(ov["active_commit_contributors"], 1)
        commits = max(ov["total_commits"], 1)

        items.append(
            {
                "repository_id": repo.id,
                "full_name": repo.full_name,
                "primary_language": repo.primary_language,
                "raw_metrics": {
                    "stars_count": repo.stars_count,
                    "total_commits": ov["total_commits"],
                    "total_churn": ov["total_churn"],
                    "total_issues": ov["total_issues"],
                    "total_pull_requests": ov["total_pull_requests"],
                    "total_releases": ov["total_releases"],
                    "active_commit_authors": ov["active_commit_contributors"],
                    "active_months": ov["active_months"],
                },
                "normalized_metrics": {
                    "commits_per_month": round(ov["total_commits"] / months, 2),
                    "commits_per_active_author": round(ov["total_commits"] / authors, 2),
                    "churn_per_commit": round(ov["total_churn"] / commits, 2),
                    "issue_closure_rate_pct": iss["closure_rate_pct"],
                    "median_issue_resolution_hours": iss["median_resolution_hours"],
                    "pr_merge_rate_pct": pr["merge_rate_pct"],
                    "median_pr_merge_hours": pr["median_merge_hours"],
                    "open_pr_backlog_per_author": round(pr["open_backlog"] / authors, 2),
                    "releases_per_year": rel["releases_per_year"],
                    "top_3_contributor_share_pct": contrib["top_3_share_pct"],
                    "commit_gini": contrib["gini_coefficient"],
                },
                "recent_monthly_commits": data["monthly_trends"][-12:],
            }
        )

    return {
        "repositories": items,
        "normalization_notes": [
            "Commit and release counts are normalized by repository active age (commits/month, releases/year) and contributor count (commits/author).",
            "Churn is normalized per commit to avoid penalizing older or larger codebases.",
            "Issue and PR speeds use medians rather than means to resist long-tail stale ticket outliers.",
            "Note: GitHub API issue/PR totals reflect synced pages; bare Git commit history covers full repository history.",
        ],
    }
