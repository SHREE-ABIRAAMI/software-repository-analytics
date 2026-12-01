"""Data quality, feature drift (PSI + KS), prediction shift, and performance monitoring."""

from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
from scipy.stats import ks_2samp
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ml.dataset_builder import compute_features_at_date, load_repo_history_bundle
from app.models.entities import (
    DataQualityReport,
    DriftMonitoringReport,
    MLModelVersion,
    ModulePrediction,
    Repository,
    TemporalOutcomeEvaluation,
)

MONITORED_FEATURES = [
    "changes_180d",
    "churn_180d",
    "bug_fixes_180d",
    "contributors_180d",
    "top_contributor_share_180d",
    "latest_sloc",
    "latest_cc_max",
]


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _compute_psi(expected: np.ndarray, actual: np.ndarray, bins: int = 5) -> float:
    """Compute Population Stability Index (PSI) between reference and current arrays."""
    if len(expected) < 3 or len(actual) < 3:
        return 0.0
    if np.all(expected == expected[0]) and np.all(actual == actual[0]):
        return 0.0 if expected[0] == actual[0] else 1.0
    quantiles = np.linspace(0, 100, bins + 1)
    edges = np.unique(np.percentile(expected, quantiles))
    if len(edges) < 2:
        return 0.0
    edges[0] = -np.inf
    edges[-1] = np.inf
    exp_counts, _ = np.histogram(expected, bins=edges)
    act_counts, _ = np.histogram(actual, bins=edges)
    exp_pct = np.clip(exp_counts / max(len(expected), 1), 1e-4, 1.0)
    act_pct = np.clip(act_counts / max(len(actual), 1), 1e-4, 1.0)
    psi = float(np.sum((act_pct - exp_pct) * np.log(act_pct / exp_pct)))
    return round(max(psi, 0.0), 4)


def run_drift_monitoring(db: Session, repo: Repository) -> dict[str, Any]:
    """Check feature drift, prediction shift, data quality changes, and outcome degradation."""
    history = load_repo_history_bundle(db, repo)
    active_model = db.scalar(
        select(MLModelVersion)
        .where(MLModelVersion.is_active.is_(True))
        .order_by(MLModelVersion.id.desc())
    )
    alerts: list[str] = []
    feature_drift: dict[str, Any] = {}
    drifted_count = 0

    if history.first_commit_at and history.observation_end_at:
        span = (history.observation_end_at - history.first_commit_at).days
        if span >= 180:
            ref_date = history.first_commit_at + timedelta(days=span // 2)
            cur_date = history.observation_end_at
            ref_rows = compute_features_at_date(history, ref_date)
            cur_rows = compute_features_at_date(history, cur_date)
            if ref_rows and cur_rows:
                for feat in MONITORED_FEATURES:
                    ref_arr = np.array([float(r[feat]) for r in ref_rows], dtype=float)
                    cur_arr = np.array([float(r[feat]) for r in cur_rows], dtype=float)
                    psi = _compute_psi(ref_arr, cur_arr)
                    ks_res = ks_2samp(ref_arr, cur_arr)
                    drifted = psi >= 0.25 or (ks_res.pvalue < 0.01 and ks_res.statistic >= 0.25)
                    if drifted:
                        drifted_count += 1
                        alerts.append(
                            f"Feature drift detected in '{feat}': PSI={psi}, KS={ks_res.statistic:.3f} (p={ks_res.pvalue:.4f})."
                        )
                    feature_drift[feat] = {
                        "psi": psi,
                        "ks_stat": round(float(ks_res.statistic), 4),
                        "ks_pvalue": round(float(ks_res.pvalue), 4),
                        "ref_mean": round(float(np.mean(ref_arr)), 3),
                        "cur_mean": round(float(np.mean(cur_arr)), 3),
                        "drifted": bool(drifted),
                    }

    # Prediction distribution shift across last two ModulePrediction batches
    pred_batches = db.scalars(
        select(ModulePrediction.created_at)
        .where(ModulePrediction.repository_id == repo.id)
        .distinct()
        .order_by(ModulePrediction.created_at.desc())
        .limit(2)
    ).all()
    prediction_drift: dict[str, Any] = {"batches_compared": len(pred_batches)}
    if len(pred_batches) == 2:
        cur_p = np.array(
            db.scalars(
                select(ModulePrediction.risk_probability).where(
                    ModulePrediction.repository_id == repo.id,
                    ModulePrediction.created_at == pred_batches[0],
                )
            ).all(),
            dtype=float,
        )
        prev_p = np.array(
            db.scalars(
                select(ModulePrediction.risk_probability).where(
                    ModulePrediction.repository_id == repo.id,
                    ModulePrediction.created_at == pred_batches[1],
                )
            ).all(),
            dtype=float,
        )
        if len(cur_p) > 0 and len(prev_p) > 0:
            mean_shift = round(float(np.mean(cur_p) - np.mean(prev_p)), 4)
            psi_p = _compute_psi(prev_p, cur_p)
            prediction_drift.update(
                {
                    "previous_mean_prob": round(float(np.mean(prev_p)), 4),
                    "current_mean_prob": round(float(np.mean(cur_p)), 4),
                    "mean_shift": mean_shift,
                    "psi": psi_p,
                }
            )
            if abs(mean_shift) >= 0.15 or psi_p >= 0.25:
                alerts.append(
                    f"Prediction distribution shift detected: mean probability changed by {mean_shift:+.3f} (PSI={psi_p})."
                )

    # Data quality changes across latest two DQ reports
    dq_reports = db.scalars(
        select(DataQualityReport)
        .where(DataQualityReport.repository_id == repo.id)
        .order_by(DataQualityReport.id.desc())
        .limit(2)
    ).all()
    dq_delta: dict[str, Any] = {"reports_compared": len(dq_reports)}
    if dq_reports:
        latest_comp = float((dq_reports[0].summary or {}).get("completeness_pct", 100.0))
        dq_delta["latest_completeness_pct"] = latest_comp
        if len(dq_reports) == 2:
            prev_comp = float((dq_reports[1].summary or {}).get("completeness_pct", 100.0))
            delta = round(latest_comp - prev_comp, 2)
            dq_delta["completeness_delta_pct"] = delta
            if delta <= -5.0:
                alerts.append(
                    f"Data quality completeness dropped by {abs(delta)}% (from {prev_comp}% to {latest_comp}%)."
                )

    # Performance monitoring from completed TemporalOutcomeEvaluation records
    eval_rows = db.scalars(
        select(TemporalOutcomeEvaluation).where(
            TemporalOutcomeEvaluation.repository_id == repo.id,
            TemporalOutcomeEvaluation.actual_outcome.is_not(None),
        )
    ).all()
    if eval_rows and active_model is not None:
        acc_rate = sum(1 for e in eval_rows if e.correct) / len(eval_rows)
        dq_delta["evaluated_outcomes_count"] = len(eval_rows)
        dq_delta["evaluated_accuracy"] = round(acc_rate, 4)
        if acc_rate < 0.55:
            alerts.append(
                f"Evaluated post-window prediction accuracy degraded to {acc_rate:.1%} across {len(eval_rows)} outcomes."
            )

    overall_status = (
        "drift_detected"
        if drifted_count >= 2 or len(alerts) >= 2
        else "warning"
        if alerts
        else "healthy"
    )
    report = DriftMonitoringReport(
        repository_id=repo.id,
        model_version_id=active_model.id if active_model else None,
        checked_at=datetime.now(UTC),
        overall_status=overall_status,
        drifted_features_count=drifted_count,
        feature_drift=feature_drift,
        prediction_drift=prediction_drift,
        data_quality_delta=dq_delta,
        alerts=alerts,
    )
    db.add(report)
    db.commit()
    db.refresh(report)

    return {
        "id": report.id,
        "repository_id": repo.id,
        "checked_at": report.checked_at.isoformat(),
        "overall_status": overall_status,
        "drifted_features_count": drifted_count,
        "feature_drift": feature_drift,
        "prediction_drift": prediction_drift,
        "data_quality_delta": dq_delta,
        "alerts": alerts,
    }
