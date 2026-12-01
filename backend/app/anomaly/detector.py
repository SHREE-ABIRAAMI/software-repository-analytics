"""Development anomaly detection comparing MAD Modified Z-Score and Isolation Forest."""

from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

import numpy as np
from sklearn.ensemble import IsolationForest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.entities import AnomalyEvent, Commit, Issue, PullRequest, Repository

BUG_KEYWORDS = ("bug", "defect", "regression")
MONITORED_METRICS = [
    "commits",
    "churn",
    "bug_issues_opened",
    "prs_opened",
    "active_authors",
]


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _modified_z_scores(values: np.ndarray) -> tuple[float, np.ndarray]:
    median = float(np.median(values))
    abs_dev = np.abs(values - median)
    mad = float(np.median(abs_dev))
    if mad > 1e-9:
        z = 0.6745 * (values - median) / mad
        return median, z
    std = float(np.std(values))
    if std > 1e-9:
        return median, (values - median) / std
    return median, np.zeros_like(values, dtype=float)


def detect_repository_anomalies(db: Session, repo: Repository) -> dict[str, Any]:
    """Detect unusual monthly development activity using MAD Z-Score + Isolation Forest."""
    commits = db.scalars(select(Commit).where(Commit.repository_id == repo.id)).all()
    issues = db.scalars(select(Issue).where(Issue.repository_id == repo.id)).all()
    prs = db.scalars(select(PullRequest).where(PullRequest.repository_id == repo.id)).all()

    monthly: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "commits": 0,
            "churn": 0,
            "bug_issues_opened": 0,
            "prs_opened": 0,
            "authors": set(),
        }
    )

    for c in commits:
        dt = _utc(c.authored_at)
        if not dt:
            continue
        mk = dt.strftime("%Y-%m")
        monthly[mk]["commits"] += 1
        monthly[mk]["churn"] += c.insertions + c.deletions
        if c.author_id is not None:
            monthly[mk]["authors"].add(c.author_id)

    min_issue_month: str | None = None
    for iss in issues:
        dt = _utc(iss.created_at)
        if not dt:
            continue
        mk = dt.strftime("%Y-%m")
        if min_issue_month is None or mk < min_issue_month:
            min_issue_month = mk
        is_bug = any(any(k in lbl.lower() for k in BUG_KEYWORDS) for lbl in (iss.labels or []))
        if is_bug:
            monthly[mk]["bug_issues_opened"] += 1

    min_pr_month: str | None = None
    for pr in prs:
        dt = _utc(pr.created_at)
        if not dt:
            continue
        mk = dt.strftime("%Y-%m")
        if min_pr_month is None or mk < min_pr_month:
            min_pr_month = mk
        monthly[mk]["prs_opened"] += 1

    db.execute(delete(AnomalyEvent).where(AnomalyEvent.repository_id == repo.id))

    months = sorted(monthly.keys())
    if len(months) < 6:
        db.commit()
        return {
            "repository_id": repo.id,
            "months_evaluated": len(months),
            "methods_compared": ["mad_zscore", "isolation_forest"],
            "note": "Need at least 6 monthly windows for statistical anomaly detection.",
            "anomalies": [],
        }

    matrix = np.array(
        [
            [
                float(monthly[m]["commits"]),
                float(monthly[m]["churn"]),
                float(monthly[m]["bug_issues_opened"]),
                float(monthly[m]["prs_opened"]),
                float(len(monthly[m]["authors"])),
            ]
            for m in months
        ],
        dtype=float,
    )

    # Method 1: Robust MAD Modified Z-Score per metric (bounded to synced coverage window)
    mad_flags: dict[str, list[dict[str, Any]]] = defaultdict(list)
    coverage_start = {
        "commits": months[0],
        "churn": months[0],
        "active_authors": months[0],
        "bug_issues_opened": min_issue_month,
        "prs_opened": min_pr_month,
    }
    for col_idx, metric in enumerate(MONITORED_METRICS):
        start_m = coverage_start.get(metric)
        if start_m is None:
            continue
        valid_indices = [i for i, mk in enumerate(months) if mk >= start_m]
        if len(valid_indices) < 6:
            continue
        col = matrix[valid_indices, col_idx]
        median, zscores = _modified_z_scores(col)
        for local_idx, m_idx in enumerate(valid_indices):
            m_key = months[m_idx]
            z = float(zscores[local_idx])
            if abs(z) >= 2.8:
                direction = "spike" if z > 0 else "drop"
                severity = "high" if abs(z) >= 4.0 else "medium"
                mad_flags[m_key].append(
                    {
                        "metric": metric,
                        "observed": float(col[local_idx]),
                        "median": round(median, 2),
                        "score": round(abs(z), 2),
                        "severity": severity,
                        "direction": direction,
                    }
                )

    # Method 2: Isolation Forest on Git-complete multivariate vectors [commits, churn, active_authors]
    iforest_flagged: dict[str, float] = {}
    if len(months) >= 12:
        git_matrix = matrix[:, [0, 1, 4]]
        iso = IsolationForest(contamination=0.08, random_state=42)
        preds = iso.fit_predict(git_matrix)
        scores = -iso.decision_function(git_matrix)
        for idx, pred in enumerate(preds):
            if pred == -1:
                iforest_flagged[months[idx]] = round(float(scores[idx]), 4)

    events_out: list[dict[str, Any]] = []
    now = datetime.now(UTC)

    for m_key in sorted(set(mad_flags.keys()) | set(iforest_flagged.keys()), reverse=True):
        m_list = mad_flags.get(m_key, [])
        iso_score = iforest_flagged.get(m_key)
        if m_list:
            top = max(m_list, key=lambda x: x["score"])
            method = "mad+isolation_forest" if iso_score is not None else "mad_zscore"
            sev = "high" if (top["severity"] == "high" or iso_score is not None) else "medium"
            desc = (
                f"Unusual {top['metric']} {top['direction']} in {m_key}: observed {top['observed']:.0f} "
                f"vs median {top['median']:.1f} (Modified Z={top['score']})"
                + (f"; corroborated by Isolation Forest (score={iso_score})." if iso_score is not None else ".")
            )
            ev = AnomalyEvent(
                repository_id=repo.id,
                period_key=m_key,
                detector_method=method,
                metric_name=top["metric"],
                observed_value=top["observed"],
                baseline_median=top["median"],
                anomaly_score=top["score"],
                severity=sev,
                description=desc,
                detected_at=now,
            )
            db.add(ev)
            events_out.append(
                {
                    "period_key": m_key,
                    "detector_method": method,
                    "metric_name": top["metric"],
                    "observed_value": top["observed"],
                    "baseline_median": top["median"],
                    "anomaly_score": top["score"],
                    "severity": sev,
                    "description": desc,
                }
            )
        elif iso_score is not None:
            # Multivariate anomaly without single-metric MAD trigger
            row_vals = monthly[m_key]
            desc = (
                f"Multivariate activity anomaly in {m_key} detected by Isolation Forest "
                f"(commits={row_vals['commits']}, churn={row_vals['churn']}, authors={len(row_vals['authors'])})."
            )
            ev = AnomalyEvent(
                repository_id=repo.id,
                period_key=m_key,
                detector_method="isolation_forest",
                metric_name="multivariate_activity",
                observed_value=float(row_vals["commits"]),
                baseline_median=float(np.median(matrix[:, 0])),
                anomaly_score=iso_score,
                severity="medium",
                description=desc,
                detected_at=now,
            )
            db.add(ev)
            events_out.append(
                {
                    "period_key": m_key,
                    "detector_method": "isolation_forest",
                    "metric_name": "multivariate_activity",
                    "observed_value": float(row_vals["commits"]),
                    "baseline_median": float(np.median(matrix[:, 0])),
                    "anomaly_score": iso_score,
                    "severity": "medium",
                    "description": desc,
                }
            )

    db.commit()
    return {
        "repository_id": repo.id,
        "months_evaluated": len(months),
        "methods_compared": ["mad_zscore", "isolation_forest"] if len(months) >= 12 else ["mad_zscore"],
        "mad_flagged_months": len(mad_flags),
        "isolation_forest_flagged_months": len(iforest_flagged),
        "note": "Anomaly detection identifies unusual historical activity (spikes/drops) and is distinct from future bug-maintenance ML prediction.",
        "anomalies": events_out[:40],
    }
