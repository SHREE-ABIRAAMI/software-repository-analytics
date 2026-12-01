"""Phase 4 REST API routes: SHAP, cross-repo eval, benchmarking, temporal eval, drift, experiments."""

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select

from app.analytics.benchmarking import build_repository_benchmark
from app.api.dependencies import DBSession, get_repo_or_404
from app.ml.cross_repo import (
    list_cross_repo_evaluations,
    run_cross_repository_evaluation,
)
from app.ml.monitoring import run_drift_monitoring
from app.ml.temporal_eval import evaluate_temporal_outcomes
from app.ml.trainer import InsufficientTrainingDataError
from app.models.entities import (
    DriftMonitoringReport,
    ExperimentRun,
    Repository,
    TemporalOutcomeEvaluation,
)

router = APIRouter(prefix="/api/v1", tags=["Phase 4 Explainability, Eval & Monitoring"])


class CrossRepoEvalRequest(BaseModel):
    """Optional repository ID subset for leave-one-repository-out evaluation."""

    repository_ids: list[int] | None = None
    horizon_days: int = 90
    feature_window_days: int = 180


@router.post("/ml/cross-repo-eval")
def run_cross_repo_eval(
    db: DBSession, payload: CrossRepoEvalRequest | None = None
) -> dict[str, Any]:
    """Run Leave-One-Repository-Out cross-project generalization evaluation."""
    req = payload or CrossRepoEvalRequest()
    if req.repository_ids:
        repos = list(
            db.scalars(select(Repository).where(Repository.id.in_(req.repository_ids))).all()
        )
    else:
        repos = list(db.scalars(select(Repository)).all())
    try:
        return run_cross_repository_evaluation(
            db=db,
            repos=repos,
            horizon_days=req.horizon_days,
            feature_window_days=req.feature_window_days,
        )
    except InsufficientTrainingDataError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": str(exc), "diagnostics": exc.diagnostics},
        ) from exc


@router.get("/ml/cross-repo-eval")
def get_cross_repo_evals(db: DBSession) -> list[dict[str, Any]]:
    """List stored cross-repository generalization evaluation results."""
    return list_cross_repo_evaluations(db=db)


@router.get("/ml/experiments")
def list_experiments(db: DBSession) -> list[dict[str, Any]]:
    """List tracked ML experiments (datasets, features, hyperparameters, and metrics)."""
    rows = db.scalars(select(ExperimentRun).order_by(ExperimentRun.id.desc()).limit(30)).all()
    return [
        {
            "id": e.id,
            "run_name": e.run_name,
            "model_version_id": e.model_version_id,
            "validation_strategy": e.validation_strategy,
            "dataset_hash": e.dataset_hash,
            "feature_count": len(e.feature_definitions),
            "hyperparameters": e.hyperparameters,
            "metrics": e.metrics,
            "duration_seconds": e.duration_seconds,
            "created_at": e.created_at.isoformat(),
        }
        for e in rows
    ]


@router.get("/analytics/benchmark")
def benchmark_repositories(
    db: DBSession,
    repo_ids: Annotated[str | None, Query(description="Optional comma-separated repo IDs")] = None,
) -> dict[str, Any]:
    """Benchmark repositories across maintenance activity, complexity, hotspots, and risk."""
    if repo_ids:
        try:
            ids = [int(x.strip()) for x in repo_ids.split(",") if x.strip()]
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="repo_ids must be comma-separated integers.",
            ) from exc
        repos = list(db.scalars(select(Repository).where(Repository.id.in_(ids))).all())
    else:
        repos = list(db.scalars(select(Repository).order_by(Repository.id.asc())).all())
    return build_repository_benchmark(db=db, repos=repos)


@router.post("/repositories/{repo_id}/temporal-eval")
def run_temporal_evaluation(repo_id: int, db: DBSession) -> dict[str, Any]:
    """Evaluate stored & historical predictions against observed future maintenance outcomes."""
    repo = get_repo_or_404(db, repo_id)
    return evaluate_temporal_outcomes(db=db, repo=repo)


@router.get("/repositories/{repo_id}/temporal-eval")
def get_temporal_evaluation(repo_id: int, db: DBSession) -> dict[str, Any]:
    """Retrieve stored temporal outcome evaluation records for a repository."""
    repo = get_repo_or_404(db, repo_id)
    rows = db.scalars(
        select(TemporalOutcomeEvaluation)
        .where(TemporalOutcomeEvaluation.repository_id == repo.id)
        .order_by(TemporalOutcomeEvaluation.prediction_date.desc())
        .limit(100)
    ).all()
    counts = {
        "evaluated_positive": 0,
        "evaluated_negative": 0,
        "pending_incomplete_window": 0,
        "excluded_ambiguous": 0,
    }
    for r in rows:
        counts[r.evaluation_status] = counts.get(r.evaluation_status, 0) + 1
    return {
        "repository_id": repo.id,
        "status_counts": counts,
        "evaluations": [
            {
                "file_path": r.file_path,
                "prediction_date": r.prediction_date.date().isoformat(),
                "window_end_date": r.window_end_date.date().isoformat(),
                "horizon_days": r.horizon_days,
                "predicted_prob": r.predicted_prob,
                "predicted_tier": r.predicted_tier,
                "evaluation_status": r.evaluation_status,
                "actual_outcome": r.actual_outcome,
                "correct": r.correct,
                "linked_bug_issues": r.linked_bug_issues,
            }
            for r in rows
        ],
    }


@router.post("/repositories/{repo_id}/monitoring/drift")
def run_drift_check(repo_id: int, db: DBSession) -> dict[str, Any]:
    """Compute feature drift (PSI + KS), prediction shift, and DQ/performance alerts."""
    repo = get_repo_or_404(db, repo_id)
    return run_drift_monitoring(db=db, repo=repo)


@router.get("/repositories/{repo_id}/monitoring/drift")
def list_drift_reports(repo_id: int, db: DBSession) -> list[dict[str, Any]]:
    """List drift monitoring history for a repository."""
    repo = get_repo_or_404(db, repo_id)
    rows = db.scalars(
        select(DriftMonitoringReport)
        .where(DriftMonitoringReport.repository_id == repo.id)
        .order_by(DriftMonitoringReport.id.desc())
        .limit(15)
    ).all()
    return [
        {
            "id": r.id,
            "repository_id": r.repository_id,
            "checked_at": r.checked_at.isoformat(),
            "overall_status": r.overall_status,
            "drifted_features_count": r.drifted_features_count,
            "feature_drift": r.feature_drift,
            "prediction_drift": r.prediction_drift,
            "data_quality_delta": r.data_quality_delta,
            "alerts": r.alerts,
        }
        for r in rows
    ]
