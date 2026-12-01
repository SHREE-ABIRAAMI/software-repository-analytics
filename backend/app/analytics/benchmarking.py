"""Multi-repository maintenance benchmarking with comparability annotations."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analytics.service import compute_repository_analytics
from app.hotspots.service import compute_maintenance_hotspots, get_static_complexity_trends
from app.models.entities import (
    CrossRepoEvaluation,
    Repository,
    RepositoryRiskAssessment,
)


def build_repository_benchmark(db: Session, repos: list[Repository]) -> dict[str, Any]:
    """Compare repositories across activity, complexity, hotspots, and predictive risk."""
    entries: list[dict[str, Any]] = []

    for repo in repos:
        an = compute_repository_analytics(db, repo)
        ov = an["overview"]
        iss = an["issue_analytics"]
        pr = an["pull_request_analytics"]
        contrib = an["contributor_analytics"]

        hs = compute_maintenance_hotspots(db, repo, python_only=True, limit=100)
        hotspots_list = hs.get("hotspots", [])
        top_hotspot = hotspots_list[0] if hotspots_list else None
        high_hotspot_cnt = sum(
            1 for h in hotspots_list if h["heuristic_hotspot_score"] >= 50.0
        )

        sa = get_static_complexity_trends(db, repo)
        latest_snap = sa["snapshot_trends"][-1] if sa["snapshot_trends"] else None

        latest_risk = db.scalar(
            select(RepositoryRiskAssessment)
            .where(RepositoryRiskAssessment.repository_id == repo.id)
            .order_by(RepositoryRiskAssessment.id.desc())
        )
        latest_lopo = db.scalar(
            select(CrossRepoEvaluation)
            .where(CrossRepoEvaluation.test_repo_id == repo.id)
            .order_by(CrossRepoEvaluation.id.desc())
        )

        months = max(ov["active_months"], 1.0)
        authors = max(ov["active_commit_contributors"], 1)
        commits = max(ov["total_commits"], 1)

        entries.append(
            {
                "repository_id": repo.id,
                "full_name": repo.full_name,
                "primary_language": repo.primary_language,
                "maintenance_activity": {
                    "commits_per_month": round(ov["total_commits"] / months, 2),
                    "churn_per_commit": round(ov["total_churn"] / commits, 2),
                    "commit_trend_90d_pct": ov["commit_trend_90d_pct"],
                    "bug_labeled_issues_synced": iss["bug_labeled_issues"],
                },
                "process_health": {
                    "issue_closure_rate_pct": iss["closure_rate_pct"],
                    "median_issue_resolution_hours": iss["median_resolution_hours"],
                    "open_pr_backlog": pr["open_backlog"],
                    "pr_merge_rate_pct": pr["merge_rate_pct"],
                    "top_3_contributor_share_pct": contrib["top_3_share_pct"],
                    "commit_gini": contrib["gini_coefficient"],
                    "active_authors": authors,
                },
                "code_and_hotspots": {
                    "latest_avg_cc": latest_snap["avg_cc"] if latest_snap else None,
                    "latest_max_cc": latest_snap["max_cc"] if latest_snap else None,
                    "latest_avg_mi": (
                        latest_snap["avg_maintainability_index"] if latest_snap else None
                    ),
                    "high_heuristic_hotspots": high_hotspot_cnt,
                    "top_hotspot_file": top_hotspot["file_path"] if top_hotspot else None,
                    "top_hotspot_score": (
                        top_hotspot["heuristic_hotspot_score"] if top_hotspot else None
                    ),
                },
                "predictive_risk": (
                    {
                        "overall_risk_tier": latest_risk.overall_risk_tier,
                        "composite_score": latest_risk.composite_score,
                        "high_risk_modules": latest_risk.high_risk_modules,
                    }
                    if latest_risk
                    else None
                ),
                "cross_repo_model_perf": (
                    {
                        "algorithm": latest_lopo.algorithm,
                        "pr_auc": latest_lopo.test_metrics.get("pr_auc"),
                        "mcc": latest_lopo.test_metrics.get("mcc"),
                        "positive_rate": latest_lopo.positive_rate,
                    }
                    if latest_lopo
                    else None
                ),
            }
        )

    return {
        "repositories": entries,
        "comparability_warnings": [
            "Raw bug-labeled issue counts and PR backlogs depend on each project's labeling practices and GitHub API sync depth (not directly comparable without matching label coverage).",
            "Heuristic hotspot scores are normalized per-repository (0-100 relative to each repo's own max churn/complexity) and indicate intra-repo priority, NOT absolute cross-repo defect density.",
            "Normalized velocity (commits/month, churn/commit), median resolution speeds, Gini concentration, and static complexity averages ARE directly comparable across Python repositories.",
        ],
    }
