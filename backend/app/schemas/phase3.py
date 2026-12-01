"""Pydantic schemas for Phase 3 predictive ML and anomaly detection APIs."""

from pydantic import BaseModel, Field


class TrainModelRequest(BaseModel):
    """Training configuration for predictive maintenance ML."""

    repository_ids: list[int] | None = None
    horizon_days: int = Field(default=90, ge=30, le=180)
    feature_window_days: int = Field(default=180, ge=60, le=365)
    min_positives: int = Field(default=12, ge=4, le=500)


class PredictRequest(BaseModel):
    """Optional model version selector for running predictions."""

    model_version_id: int | None = None

