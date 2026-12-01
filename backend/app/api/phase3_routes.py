"""Phase 3 REST API routes: ML training, predictions, repo risk, and anomalies."""

from typing import Any

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.anomaly.detector import detect_repository_anomalies
from app.api.dependencies import DBSession, get_repo_or_404
from app.ml.predictor import run_repository_prediction
from app.ml.trainer import InsufficientTrainingDataError, train_predictive_models
from app.models.entities import (
    AnomalyEvent,
    MLModelVersion,
    ModulePrediction,
    Repository,
    RepositoryRiskAssessment,
)
from app.schemas.phase3 import PredictRequest, TrainModelRequest

router = APIRouter(prefix="/api/v1", tags=["Phase 3 Predictive ML & Anomalies"])


@router.post("/ml/train")
def train_model_endpoint(
    db: DBSession, payload: TrainModelRequest | None = None
) -> dict[str, Any]:
    """Train and temporally evaluate predictive maintenance classifiers."""
    req = payload or TrainModelRequest()
    if req.repository_ids:
        repos = list(
            db.scalars(select(Repository).where(Repository.id.in_(req.repository_ids))).all()
        )
    else:
        repos = list(db.scalars(select(Repository)).all())

    if not repos:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No ingested repositories available for training.",
        )

    try:
        return train_predictive_models(
            db=db,
            repos=repos,
            horizon_days=req.horizon_days,
            feature_window_days=req.feature_window_days,
            min_positives=req.min_positives,
        )
    except InsufficientTrainingDataError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": str(exc), "diagnostics": exc.diagnostics},
        ) from exc


@router.get("/ml/models")
def list_models(db: DBSession) -> list[dict[str, Any]]:
    """List trained predictive maintenance model versions and evaluation metrics."""
    rows = db.scalars(select(MLModelVersion).order_by(MLModelVersion.id.desc())).all()
    return [
        {
            "id": m.id,
            "version_tag": m.version_tag,
            "algorithm": m.algorithm,
            "prediction_horizon_days": m.prediction_horizon_days,
            "feature_window_days": m.feature_window_days,
            "feature_names": m.feature_names,
            "training_repo_ids": m.training_repo_ids,
            "train_rows": m.train_rows,
            "val_rows": m.val_rows,
            "test_rows": m.test_rows,
            "positive_rate": m.positive_rate,
            "validation_metrics": m.validation_metrics,
            "test_metrics": m.test_metrics,
            "is_active": m.is_active,
            "notes": m.notes,
            "created_at": m.created_at.isoformat(),
        }
        for m in rows
    ]


@router.post("/repositories/{repo_id}/predict")
def predict_repository(
    repo_id: int,
    db: DBSession,
    payload: PredictRequest | None = None,
) -> dict[str, Any]:
    """Run active predictive model on a repository and aggregate repo-level risk."""
    repo = get_repo_or_404(db, repo_id)
    req = payload or PredictRequest()
    try:
        return run_repository_prediction(
            db=db, repo=repo, model_version_id=req.model_version_id
        )
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/repositories/{repo_id}/predictions")
def get_repository_predictions(repo_id: int, db: DBSession) -> dict[str, Any]:
    """Retrieve latest stored module predictions, repo risk assessment, and run history."""
    repo = get_repo_or_404(db, repo_id)
    latest_assessment = db.scalar(
        select(RepositoryRiskAssessment)
        .where(RepositoryRiskAssessment.repository_id == repo.id)
        .order_by(RepositoryRiskAssessment.id.desc())
    )
    history_rows = db.scalars(
        select(RepositoryRiskAssessment)
        .where(RepositoryRiskAssessment.repository_id == repo.id)
        .order_by(RepositoryRiskAssessment.id.desc())
        .limit(10)
    ).all()

    if latest_assessment is None:
        return {
            "repository_id": repo.id,
            "repository_risk": None,
            "module_predictions": [],
            "assessment_history": [],
        }

    model_row = db.get(MLModelVersion, latest_assessment.model_version_id)
    # Fetch predictions from the most recent prediction timestamp/model batch
    latest_pred_row = db.scalar(
        select(ModulePrediction)
        .where(
            ModulePrediction.repository_id == repo.id,
            ModulePrediction.model_version_id == latest_assessment.model_version_id,
        )
        .order_by(ModulePrediction.created_at.desc())
    )
    preds = []
    if latest_pred_row is not None:
        preds = db.scalars(
            select(ModulePrediction)
            .where(
                ModulePrediction.repository_id == repo.id,
                ModulePrediction.model_version_id == latest_assessment.model_version_id,
                ModulePrediction.created_at == latest_pred_row.created_at,
            )
            .order_by(ModulePrediction.risk_probability.desc())
        ).all()

    return {
        "repository_id": repo.id,
        "model_version": (
            {
                "id": model_row.id,
                "version_tag": model_row.version_tag,
                "algorithm": model_row.algorithm,
                "horizon_days": model_row.prediction_horizon_days,
            }
            if model_row
            else None
        ),
        "repository_risk": {
            "overall_risk_tier": latest_assessment.overall_risk_tier,
            "composite_score": latest_assessment.composite_score,
            "high_risk_modules": latest_assessment.high_risk_modules,
            "medium_risk_modules": latest_assessment.medium_risk_modules,
            "low_risk_modules": latest_assessment.low_risk_modules,
            "indicators": latest_assessment.indicators,
            "justification": latest_assessment.justification,
            "assessed_at": latest_assessment.assessed_at.isoformat(),
        },
        "module_predictions": [
            {
                "id": p.id,
                "file_path": p.file_path,
                "risk_probability": p.risk_probability,
                "risk_tier": p.risk_tier,
                "prediction_date": p.prediction_date.isoformat(),
                "horizon_days": p.horizon_days,
                "feature_snapshot": p.feature_snapshot,
                "evidence": p.evidence,
                "shap_explanations": p.shap_explanations,
            }
            for p in preds
        ],
        "assessment_history": [
            {
                "id": h.id,
                "assessed_at": h.assessed_at.isoformat(),
                "overall_risk_tier": h.overall_risk_tier,
                "composite_score": h.composite_score,
                "high_risk_modules": h.high_risk_modules,
                "medium_risk_modules": h.medium_risk_modules,
                "low_risk_modules": h.low_risk_modules,
            }
            for h in history_rows
        ],
    }


@router.post("/repositories/{repo_id}/anomalies/detect")
def run_anomaly_detection(repo_id: int, db: DBSession) -> dict[str, Any]:
    """Detect unusual repository development activity using MAD + Isolation Forest."""
    repo = get_repo_or_404(db, repo_id)
    return detect_repository_anomalies(db=db, repo=repo)


@router.get("/repositories/{repo_id}/anomalies")
def list_anomalies(repo_id: int, db: DBSession) -> dict[str, Any]:
    """List stored development anomaly alerts for a repository."""
    repo = get_repo_or_404(db, repo_id)
    rows = db.scalars(
        select(AnomalyEvent)
        .where(AnomalyEvent.repository_id == repo.id)
        .order_by(AnomalyEvent.period_key.desc(), AnomalyEvent.anomaly_score.desc())
    ).all()
    return {
        "repository_id": repo.id,
        "anomalies": [
            {
                "id": a.id,
                "period_key": a.period_key,
                "detector_method": a.detector_method,
                "metric_name": a.metric_name,
                "observed_value": a.observed_value,
                "baseline_median": a.baseline_median,
                "anomaly_score": a.anomaly_score,
                "severity": a.severity,
                "description": a.description,
                "detected_at": a.detected_at.isoformat(),
            }
            for a in rows
        ],
    }
