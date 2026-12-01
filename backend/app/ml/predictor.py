"""Module-level risk prediction and repository-level maintenance risk aggregation."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import joblib
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ml.dataset_builder import (
    FEATURE_COLUMNS,
    compute_features_at_date,
    load_repo_history_bundle,
)
from app.ml.explainer import compute_shap_explanations
from app.models.entities import (
    AnomalyEvent,
    Issue,
    MLModelVersion,
    ModulePrediction,
    PullRequest,
    Repository,
    RepositoryRiskAssessment,
)

HIGH_RISK_THRESHOLD = 0.65
MEDIUM_RISK_THRESHOLD = 0.35


def _risk_tier(prob: float) -> str:
    if prob >= HIGH_RISK_THRESHOLD:
        return "high"
    if prob >= MEDIUM_RISK_THRESHOLD:
        return "medium"
    return "low"


def _build_module_evidence(row: dict[str, Any], horizon_days: int) -> list[str]:
    ev = [
        f"Trailing 180d activity: {row['changes_180d']} commits ({row['churn_180d']:,} churn lines); 90d: {row['changes_90d']} commits.",
        f"Historical high-confidence bug fixes: {row['bug_fixes_180d']} in 180d ({row['total_bug_fixes_to_date']} cumulative).",
        f"Contributors (180d): {row['contributors_180d']} (top contributor share {round(row['top_contributor_share_180d'] * 100, 1)}%).",
    ]
    if row["has_static_snapshot"]:
        ev.append(
            f"Latest historical static snapshot: SLOC {row['latest_sloc']}, max CC {row['latest_cc_max']}, max nesting {row['latest_max_nesting']}, MI {row['latest_mi']}."
        )
    else:
        ev.append("No static snapshot analyzed <= prediction date; static metrics imputed to 0.")
    ev.append(
        f"Scope note: predicts likelihood of bug-related maintenance within {horizon_days} days, not confirmed defect location."
    )
    return ev


def run_repository_prediction(
    db: Session,
    repo: Repository,
    model_version_id: int | None = None,
) -> dict[str, Any]:
    """Generate module-level predictions and repository-level risk assessment."""
    model_row = (
        db.get(MLModelVersion, model_version_id)
        if model_version_id is not None
        else db.scalar(
            select(MLModelVersion)
            .where(MLModelVersion.is_active.is_(True))
            .order_by(MLModelVersion.id.desc())
        )
    )
    if model_row is None:
        raise ValueError("No trained ML model version is available. Train a model first.")

    artifact_path = Path(model_row.artifact_path)
    if not artifact_path.exists():
        raise FileNotFoundError(f"Model artifact missing on disk: {artifact_path}")

    bundle_obj = joblib.load(artifact_path)
    estimator = bundle_obj["estimator"]
    feature_names: list[str] = bundle_obj.get("feature_names") or FEATURE_COLUMNS

    history = load_repo_history_bundle(db, repo)
    as_of = history.observation_end_at or datetime.now(UTC)
    feat_rows = compute_features_at_date(
        history, as_of_date=as_of, feature_window_days=model_row.feature_window_days
    )
    if not feat_rows:
        raise ValueError(f"No Python module commit history found for {repo.full_name}.")

    feat_df = pd.DataFrame(feat_rows)
    x_eval = feat_df[feature_names].to_numpy(dtype=float)
    probs = estimator.predict_proba(x_eval)[:, 1]
    x_bg = bundle_obj.get("background_sample")
    if x_bg is None:
        x_bg = x_eval
    shap_bundle = compute_shap_explanations(
        estimator=estimator,
        algorithm=model_row.algorithm,
        x_background=x_bg,
        x_eval=x_eval,
        feature_names=feature_names,
    )
    local_shaps = shap_bundle["local_explanations"]

    issues_num_by_id = {
        i.id: i.number
        for i in db.scalars(select(Issue).where(Issue.repository_id == repo.id)).all()
    }

    now = datetime.now(UTC)
    module_items: list[dict[str, Any]] = []
    high_cnt = 0
    med_cnt = 0
    low_cnt = 0

    for row, prob_raw, local_shap in zip(feat_rows, probs, local_shaps, strict=True):
        prob = round(float(prob_raw), 4)
        tier = _risk_tier(prob)
        if tier == "high":
            high_cnt += 1
        elif tier == "medium":
            med_cnt += 1
        else:
            low_cnt += 1

        evidence = _build_module_evidence(row, model_row.prediction_horizon_days)
        bug_refs = [
            {
                "issue_number": issues_num_by_id.get(iss_id),
                "pr_number": pr_num,
                "confidence": conf,
                "merged_at": dt.isoformat(),
            }
            for dt, conf, iss_id, pr_num in sorted(
                history.bug_events_by_file.get(row["file_path"], []),
                key=lambda x: x[0],
                reverse=True,
            )[:10]
        ]
        if bug_refs:
            ref_str = ", ".join(
                f"Issue #{r['issue_number']} -> PR #{r['pr_number']} ({r['confidence']})"
                for r in bug_refs[:5]
                if r["issue_number"] is not None
            )
            if ref_str:
                evidence.append(f"Traced historical bug-fix references: {ref_str}.")

        feat_snap = {col: row[col] for col in feature_names}
        shap_payload = {
            **local_shap,
            "related_bug_refs": bug_refs,
            "global_importance": shap_bundle["global_importance"][:8],
        }

        pred = ModulePrediction(
            repository_id=repo.id,
            model_version_id=model_row.id,
            file_path=row["file_path"],
            prediction_date=as_of,
            horizon_days=model_row.prediction_horizon_days,
            risk_probability=prob,
            risk_tier=tier,
            feature_snapshot=feat_snap,
            evidence=evidence,
            shap_explanations=shap_payload,
            created_at=now,
        )
        db.add(pred)
        module_items.append(
            {
                "file_path": row["file_path"],
                "risk_probability": prob,
                "risk_tier": tier,
                "prediction_date": as_of.isoformat(),
                "horizon_days": model_row.prediction_horizon_days,
                "model_version": model_row.version_tag,
                "historical_indicators": {
                    "changes_180d": row["changes_180d"],
                    "churn_180d": row["churn_180d"],
                    "bug_fixes_180d": row["bug_fixes_180d"],
                    "latest_cc_max": row["latest_cc_max"],
                    "latest_sloc": row["latest_sloc"],
                },
                "evidence": evidence,
                "shap_explanations": shap_payload,
            }
        )

    module_items.sort(key=lambda m: m["risk_probability"], reverse=True)

    # Repository-level risk aggregation (transparent composite operational score)
    top5_probs = [m["risk_probability"] for m in module_items[:5]]
    mean_top5 = sum(top5_probs) / max(len(top5_probs), 1)
    high_ratio = high_cnt / max(len(module_items), 1)

    open_issues = int(
        db.scalar(
            select(func.count(Issue.id)).where(
                Issue.repository_id == repo.id, Issue.state == "open"
            )
        )
        or 0
    )
    total_issues = int(
        db.scalar(select(func.count(Issue.id)).where(Issue.repository_id == repo.id)) or 0
    )
    open_prs = int(
        db.scalar(
            select(func.count(PullRequest.id)).where(
                PullRequest.repository_id == repo.id, PullRequest.state == "open"
            )
        )
        or 0
    )
    high_anomalies = int(
        db.scalar(
            select(func.count(AnomalyEvent.id)).where(
                AnomalyEvent.repository_id == repo.id, AnomalyEvent.severity == "high"
            )
        )
        or 0
    )

    issue_pressure = (open_issues / max(total_issues, 1)) if total_issues > 0 else 0.0
    pr_pressure = min(open_prs / 25.0, 1.0)
    anomaly_pressure = min(high_anomalies / 3.0, 1.0)

    composite_score = round(
        (
            0.45 * mean_top5
            + 0.25 * min(high_ratio * 3.0, 1.0)
            + 0.15 * issue_pressure
            + 0.10 * pr_pressure
            + 0.05 * anomaly_pressure
        )
        * 100.0,
        2,
    )
    if composite_score >= 60.0 or high_cnt >= 5:
        overall_tier = "High"
    elif composite_score >= 30.0 or high_cnt >= 1 or med_cnt >= 3:
        overall_tier = "Medium"
    else:
        overall_tier = "Low"

    justification = [
        f"Evaluated {len(module_items)} Python modules: {high_cnt} high-risk, {med_cnt} medium-risk, {low_cnt} low-risk.",
        f"Mean predicted maintenance-risk probability of top 5 modules: {round(mean_top5, 3)}.",
        f"Repository indicators: {open_issues} open issues (of {total_issues} synced), {open_prs} open PR backlog, {high_anomalies} high-severity development anomalies.",
        "Method note: Composite score (0-100) is an operational aggregation tier, NOT a calibrated probability of repository failure.",
    ]

    indicators = {
        "mean_top5_module_prob": round(mean_top5, 4),
        "high_risk_module_ratio": round(high_ratio, 4),
        "open_issues": open_issues,
        "total_issues": total_issues,
        "open_pr_backlog": open_prs,
        "high_severity_anomalies": high_anomalies,
    }

    assessment = RepositoryRiskAssessment(
        repository_id=repo.id,
        model_version_id=model_row.id,
        assessed_at=now,
        horizon_days=model_row.prediction_horizon_days,
        overall_risk_tier=overall_tier,
        composite_score=composite_score,
        high_risk_modules=high_cnt,
        medium_risk_modules=med_cnt,
        low_risk_modules=low_cnt,
        indicators=indicators,
        justification=justification,
    )
    db.add(assessment)
    db.commit()

    return {
        "repository_id": repo.id,
        "full_name": repo.full_name,
        "model_version": {
            "id": model_row.id,
            "version_tag": model_row.version_tag,
            "algorithm": model_row.algorithm,
            "horizon_days": model_row.prediction_horizon_days,
        },
        "repository_risk": {
            "overall_risk_tier": overall_tier,
            "composite_score": composite_score,
            "high_risk_modules": high_cnt,
            "medium_risk_modules": med_cnt,
            "low_risk_modules": low_cnt,
            "indicators": indicators,
            "justification": justification,
            "assessed_at": now.isoformat(),
        },
        "module_predictions": module_items,
    }
