"""File/module maintenance analytics and evidence-backed heuristic hotspot rankings."""

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import (
    ChangedFile,
    Commit,
    FileSnapshotMetric,
    Issue,
    IssuePRLink,
    PullRequest,
    PullRequestCommit,
    Repository,
)


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _is_source_file(path: str) -> bool:
    """Filter to source files by default while retaining path metadata."""
    return path.endswith(".py")


def get_static_complexity_trends(db: Session, repo: Repository) -> dict[str, Any]:
    """Aggregate historical snapshot code complexity metrics over time."""
    rows = db.scalars(
        select(FileSnapshotMetric)
        .where(FileSnapshotMetric.repository_id == repo.id)
        .order_by(FileSnapshotMetric.snapshot_at.asc(), FileSnapshotMetric.file_path.asc())
    ).all()

    by_snapshot: dict[str, dict[str, Any]] = {}
    latest_by_file: dict[str, FileSnapshotMetric] = {}

    for r in rows:
        snap_key = r.commit_sha
        bucket = by_snapshot.setdefault(
            snap_key,
            {
                "commit_sha": r.commit_sha,
                "snapshot_at": _utc(r.snapshot_at).isoformat() if r.snapshot_at else None,
                "files": 0,
                "total_sloc": 0,
                "cc_max_values": [],
                "cc_avg_values": [],
                "mi_values": [],
                "nesting_values": [],
                "fallback_count": 0,
            },
        )
        bucket["files"] += 1
        bucket["total_sloc"] += r.sloc
        bucket["cc_max_values"].append(r.cyclomatic_complexity_max)
        bucket["cc_avg_values"].append(r.cyclomatic_complexity_avg)
        if r.maintainability_index is not None:
            bucket["mi_values"].append(r.maintainability_index)
        bucket["nesting_values"].append(r.max_nesting_depth)
        if r.parse_status == "fallback":
            bucket["fallback_count"] += 1
        latest_by_file[r.file_path] = r

    trends = []
    for bucket in by_snapshot.values():
        n = max(bucket["files"], 1)
        mi_vals = bucket["mi_values"]
        trends.append(
            {
                "commit_sha": bucket["commit_sha"],
                "snapshot_at": bucket["snapshot_at"],
                "files_analyzed": bucket["files"],
                "total_sloc": bucket["total_sloc"],
                "avg_cc": round(sum(bucket["cc_avg_values"]) / n, 2),
                "max_cc": round(max(bucket["cc_max_values"], default=0.0), 2),
                "avg_maintainability_index": (
                    round(sum(mi_vals) / len(mi_vals), 2) if mi_vals else None
                ),
                "max_nesting_depth": max(bucket["nesting_values"], default=0),
                "fallback_parses": bucket["fallback_count"],
            }
        )

    latest_files = [
        {
            "file_path": r.file_path,
            "commit_sha": r.commit_sha,
            "snapshot_at": _utc(r.snapshot_at).isoformat() if r.snapshot_at else None,
            "analysis_tool": r.analysis_tool,
            "loc": r.loc,
            "sloc": r.sloc,
            "cyclomatic_complexity_avg": r.cyclomatic_complexity_avg,
            "cyclomatic_complexity_max": r.cyclomatic_complexity_max,
            "maintainability_index": r.maintainability_index,
            "function_count": r.function_count,
            "class_count": r.class_count,
            "max_function_loc": r.max_function_loc,
            "max_nesting_depth": r.max_nesting_depth,
            "import_count": r.import_count,
            "duplication_indicator": r.duplication_indicator,
        }
        for r in sorted(
            latest_by_file.values(),
            key=lambda x: (x.cyclomatic_complexity_max, x.sloc),
            reverse=True,
        )
    ]

    return {
        "repository_id": repo.id,
        "snapshot_trends": trends,
        "latest_files": latest_files,
    }


def compute_maintenance_hotspots(
    db: Session,
    repo: Repository,
    python_only: bool = True,
    limit: int = 50,
) -> dict[str, Any]:
    """Rank files using historical churn, traced bug-fixes, complexity, and ownership."""
    commits = {
        c.id: c
        for c in db.scalars(
            select(Commit).where(Commit.repository_id == repo.id)
        ).all()
    }
    commit_by_sha = {c.sha: c for c in commits.values()}
    changed_rows = db.scalars(
        select(ChangedFile).where(ChangedFile.repository_id == repo.id)
    ).all()

    latest_commit_dt = max(
        (_utc(c.authored_at) for c in commits.values() if c.authored_at),
        default=datetime.now(UTC),
    )
    cutoff_90d = latest_commit_dt - timedelta(days=90)

    # Map commit_id -> high/medium bug-fix PR/issue evidence
    issues_by_id = {
        i.id: i
        for i in db.scalars(select(Issue).where(Issue.repository_id == repo.id)).all()
    }
    prs_by_id = {
        p.id: p
        for p in db.scalars(
            select(PullRequest).where(PullRequest.repository_id == repo.id)
        ).all()
    }
    pr_commits_by_pr: dict[int, list[int]] = defaultdict(list)
    for prc in db.scalars(
        select(PullRequestCommit)
        .join(PullRequest, PullRequest.id == PullRequestCommit.pr_id)
        .where(PullRequest.repository_id == repo.id)
    ).all():
        cid = prc.commit_id or (
            commit_by_sha[prc.commit_sha].id if prc.commit_sha in commit_by_sha else None
        )
        if cid:
            pr_commits_by_pr[prc.pr_id].append(cid)
    for pr in prs_by_id.values():
        if pr.merge_commit_sha and pr.merge_commit_sha in commit_by_sha:
            cid = commit_by_sha[pr.merge_commit_sha].id
            if cid not in pr_commits_by_pr[pr.id]:
                pr_commits_by_pr[pr.id].append(cid)

    commit_bug_refs: dict[int, list[dict[str, Any]]] = defaultdict(list)
    file_bug_refs: dict[str, list[dict[str, Any]]] = defaultdict(list)
    links = db.scalars(
        select(IssuePRLink).where(
            IssuePRLink.repository_id == repo.id,
            IssuePRLink.is_bug_issue.is_(True),
            IssuePRLink.confidence.in_(["high", "medium"]),
            IssuePRLink.audit_status != "rejected",
        )
    ).all()
    for lnk in links:
        iss = issues_by_id.get(lnk.issue_id)
        pr = prs_by_id.get(lnk.pr_id)
        if not iss or not pr:
            continue
        ref_payload = {
            "issue_number": iss.number,
            "pr_number": pr.number,
            "confidence": lnk.confidence,
        }
        for cid in pr_commits_by_pr.get(pr.id, []):
            commit_bug_refs[cid].append(ref_payload)
        for mfile in lnk.modified_files or []:
            file_bug_refs[mfile].append(ref_payload)

    # Latest static metrics per file
    latest_static: dict[str, FileSnapshotMetric] = {}
    for sm in db.scalars(
        select(FileSnapshotMetric)
        .where(FileSnapshotMetric.repository_id == repo.id)
        .order_by(FileSnapshotMetric.snapshot_at.asc())
    ).all():
        latest_static[sm.file_path] = sm

    # Aggregate per-file history
    file_stats: dict[str, dict[str, Any]] = {}
    for cf in changed_rows:
        if python_only and not _is_source_file(cf.file_path):
            continue
        c = commits.get(cf.commit_id)
        if c is None:
            continue
        st = file_stats.setdefault(
            cf.file_path,
            {
                "changes": 0,
                "recent_changes_90d": 0,
                "additions": 0,
                "deletions": 0,
                "authors": Counter(),
                "monthly": defaultdict(lambda: {"changes": 0, "churn": 0}),
                "high_bug_issues": set(),
                "medium_bug_issues": set(),
                "bug_evidence": [],
                "last_modified_at": None,
            },
        )
        st["changes"] += 1
        adds = cf.additions or 0
        dels = cf.deletions or 0
        st["additions"] += adds
        st["deletions"] += dels
        if c.author_id is not None:
            st["authors"][c.author_id] += 1
        dt = _utc(c.authored_at)
        if dt:
            if dt >= cutoff_90d:
                st["recent_changes_90d"] += 1
            mk = dt.strftime("%Y-%m")
            st["monthly"][mk]["changes"] += 1
            st["monthly"][mk]["churn"] += adds + dels
            if st["last_modified_at"] is None or dt > st["last_modified_at"]:
                st["last_modified_at"] = dt

        for ref in commit_bug_refs.get(c.id, []):
            if ref["confidence"] == "high":
                st["high_bug_issues"].add(ref["issue_number"])
            else:
                st["medium_bug_issues"].add(ref["issue_number"])
            st["bug_evidence"].append(ref)

    for path, refs in file_bug_refs.items():
        if path in file_stats:
            st = file_stats[path]
            for ref in refs:
                if ref["confidence"] == "high":
                    st["high_bug_issues"].add(ref["issue_number"])
                else:
                    st["medium_bug_issues"].add(ref["issue_number"])
                if ref not in st["bug_evidence"]:
                    st["bug_evidence"].append(ref)

    if not file_stats:
        return {
            "repository_id": repo.id,
            "indicator_type": "heuristic_historical_index",
            "disclaimer": (
                "Hotspot scores are rule-based historical indicators combining churn, traced bug-fix activity, complexity, and contributor concentration — NOT validated ML defect predictions."
            ),
            "hotspots": [],
        }

    max_changes = max(st["changes"] for st in file_stats.values()) or 1
    max_churn = max(st["additions"] + st["deletions"] for st in file_stats.values()) or 1
    max_bugs = max(
        (len(st["high_bug_issues"]) + 0.5 * len(st["medium_bug_issues"]) for st in file_stats.values()),
        default=0.0,
    )
    max_cc = max(
        (latest_static[p].cyclomatic_complexity_max for p in file_stats if p in latest_static),
        default=1.0,
    ) or 1.0

    hotspots = []
    for path, st in file_stats.items():
        churn = st["additions"] + st["deletions"]
        author_total = sum(st["authors"].values())
        top_author_cnt = st["authors"].most_common(1)[0][1] if st["authors"] else 0
        top_author_share = round((top_author_cnt / max(author_total, 1)) * 100.0, 2)

        high_bugs = len(st["high_bug_issues"])
        med_bugs = len(st["medium_bug_issues"])
        sm = latest_static.get(path)

        norm_activity = 0.5 * (st["changes"] / max_changes) + 0.5 * (churn / max_churn)
        norm_bugs = (high_bugs + 0.5 * med_bugs) / max_bugs if max_bugs > 0 else 0.0
        norm_complexity = (sm.cyclomatic_complexity_max / max_cc) if sm else 0.0
        norm_ownership = top_author_share / 100.0

        heuristic_score = round(
            (0.35 * norm_bugs + 0.30 * norm_activity + 0.25 * norm_complexity + 0.10 * norm_ownership)
            * 100.0,
            2,
        )

        # Distinguish normal development vs bug-fix maintenance clearly in evidence
        evidence_reasons = [
            f"Modified in {st['changes']} commits ({churn:,} total lines churned; {st['recent_changes_90d']} changes in last 90d)."
        ]
        if high_bugs > 0 or med_bugs > 0:
            evidence_reasons.append(
                f"Traced to {high_bugs} high-confidence and {med_bugs} medium-confidence bug-fix issue(s)."
            )
        else:
            evidence_reasons.append(
                "No traced bug-fix issues linked yet — activity reflects general development churn unless issue links are incomplete."
            )
        if sm:
            evidence_reasons.append(
                f"Latest snapshot ({sm.commit_sha[:7]}): SLOC {sm.sloc}, max CC {sm.cyclomatic_complexity_max}, max nesting {sm.max_nesting_depth}, MI {sm.maintainability_index}."
            )
        if len(st["authors"]) > 0:
            evidence_reasons.append(
                f"{len(st['authors'])} contributor(s); top contributor accounts for {top_author_share}% of file commits."
            )

        hotspots.append(
            {
                "file_path": path,
                "heuristic_hotspot_score": heuristic_score,
                "change_count": st["changes"],
                "recent_changes_90d": st["recent_changes_90d"],
                "total_churn": churn,
                "additions": st["additions"],
                "deletions": st["deletions"],
                "high_confidence_bug_fixes": high_bugs,
                "medium_confidence_bug_fixes": med_bugs,
                "bug_fix_references": st["bug_evidence"][:15],
                "contributor_count": len(st["authors"]),
                "top_contributor_share_pct": top_author_share,
                "last_modified_at": (
                    st["last_modified_at"].isoformat() if st["last_modified_at"] else None
                ),
                "static_metrics": (
                    {
                        "commit_sha": sm.commit_sha,
                        "sloc": sm.sloc,
                        "cyclomatic_complexity_avg": sm.cyclomatic_complexity_avg,
                        "cyclomatic_complexity_max": sm.cyclomatic_complexity_max,
                        "maintainability_index": sm.maintainability_index,
                        "max_nesting_depth": sm.max_nesting_depth,
                        "function_count": sm.function_count,
                        "import_count": sm.import_count,
                    }
                    if sm
                    else None
                ),
                "monthly_history": [
                    {"month": mk, **st["monthly"][mk]} for mk in sorted(st["monthly"].keys())[-18:]
                ],
                "evidence": evidence_reasons,
            }
        )

    hotspots.sort(key=lambda h: (h["heuristic_hotspot_score"], h["change_count"]), reverse=True)
    return {
        "repository_id": repo.id,
        "indicator_type": "heuristic_historical_index",
        "disclaimer": (
            "Hotspot scores are rule-based historical indicators combining churn, traced bug-fix activity, complexity, and contributor concentration — NOT validated ML defect predictions."
        ),
        "total_files_evaluated": len(hotspots),
        "hotspots": hotspots[:limit],
    }
