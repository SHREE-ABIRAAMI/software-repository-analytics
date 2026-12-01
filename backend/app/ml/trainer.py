"""Time-aware ML model training, baseline comparison, and evaluation."""

import hashlib
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    f1_score,
    matthews_corrcoef,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sqlalchemy import update
from sqlalchemy.orm import Session
from xgboost import XGBClassifier

from app.core.config import get_settings
from app.ml.dataset_builder import (
    FEATURE_COLUMNS,
    DatasetBuildResult,
    build_labeled_dataset,
)
from app.ml.explainer import compute_shap_explanations
from app.models.entities import ExperimentRun, MLModelVersion, Repository


class InsufficientTrainingDataError(ValueError):
    """Raised when feasibility checks fail for defensible supervised ML training."""

    def __init__(self, message: str, diagnostics: dict[str, Any]) -> None:
        super().__init__(message)
        self.diagnostics = diagnostics


@dataclass
class TemporalSplitResult:
    """Chronological Train/Val/Test DataFrames and embargo notes."""

    train_df: pd.DataFrame
    val_df: pd.DataFrame
    test_df: pd.DataFrame
    embargo_applied: bool
    notes: list[str]


def _precision_at_k(y_true: np.ndarray, y_prob: np.ndarray, k: int) -> float | None:
    if len(y_true) == 0:
        return None
    k_eff = min(k, len(y_true))
    order = np.argsort(y_prob)[::-1][:k_eff]
    return round(float(np.mean(y_true[order])), 4)


def _calibration_bins(y_true: np.ndarray, y_prob: np.ndarray, n_bins: int = 5) -> list[dict[str, Any]]:
    bins: list[dict[str, Any]] = []
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    for i in range(n_bins):
        lo, hi = float(edges[i]), float(edges[i + 1])
        mask = (y_prob >= lo) & (y_prob <= hi if i == n_bins - 1 else y_prob < hi)
        cnt = int(mask.sum())
        if cnt == 0:
            continue
        bins.append(
            {
                "bin": f"{lo:.1f}-{hi:.1f}",
                "count": cnt,
                "mean_predicted_prob": round(float(y_prob[mask].mean()), 4),
                "observed_positive_rate": round(float(y_true[mask].mean()), 4),
            }
        )
    return bins


def evaluate_predictions(
    y_true: np.ndarray, y_prob: np.ndarray, threshold: float = 0.5
) -> dict[str, Any]:
    """Compute imbalance-aware classification and calibration metrics."""
    y_pred = (y_prob >= threshold).astype(int)
    pos_count = int(y_true.sum())
    has_both = len(np.unique(y_true)) == 2
    pr_auc = round(float(average_precision_score(y_true, y_prob)), 4) if pos_count > 0 else 0.0
    roc_auc = round(float(roc_auc_score(y_true, y_prob)), 4) if has_both else None

    return {
        "n_samples": len(y_true),
        "positives": pos_count,
        "positive_rate": round(pos_count / max(len(y_true), 1), 4),
        "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
        "f1": round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
        "pr_auc": pr_auc,
        "roc_auc": roc_auc,
        "mcc": round(float(matthews_corrcoef(y_true, y_pred)), 4) if has_both else 0.0,
        "precision_at_5": _precision_at_k(y_true, y_prob, 5),
        "precision_at_10": _precision_at_k(y_true, y_prob, 10),
        "brier_score": round(float(brier_score_loss(y_true, np.clip(y_prob, 0.0, 1.0))), 4),
        "calibration_bins": _calibration_bins(y_true, y_prob),
    }


def _temporal_split(df: pd.DataFrame, horizon_days: int) -> TemporalSplitResult:
    dates = sorted(df["prediction_date"].unique())
    n_dates = len(dates)
    if n_dates < 3:
        raise InsufficientTrainingDataError(
            "Need at least 3 distinct prediction dates for Train/Validation/Test temporal split.",
            {"distinct_prediction_dates": n_dates},
        )

    i_train = max(1, int(n_dates * 0.6))
    i_val = max(i_train + 1, int(n_dates * 0.8))
    if i_val >= n_dates:
        i_val = n_dates - 1
        i_train = max(1, i_val - 1)

    train_end_dt = dates[i_train - 1]
    val_start_target = train_end_dt + timedelta(days=horizon_days)

    notes: list[str] = []
    # Attempt strict horizon embargo between Train/Val and Val/Test
    val_dates_emb = [d for d in dates[i_train:i_val] if d >= val_start_target]
    if val_dates_emb:
        val_end_dt = val_dates_emb[-1]
        test_start_target = val_end_dt + timedelta(days=horizon_days)
        test_dates_emb = [d for d in dates[i_val:] if d >= test_start_target]
    else:
        test_dates_emb = []

    if val_dates_emb and test_dates_emb:
        train_df = df[df["prediction_date"] <= train_end_dt].copy()
        val_df = df[df["prediction_date"].isin(val_dates_emb)].copy()
        test_df = df[df["prediction_date"].isin(test_dates_emb)].copy()
        embargo_applied = True
        notes.append(f"Applied {horizon_days}-day temporal embargo between Train, Val, and Test.")
    else:
        train_df = df[df["prediction_date"].isin(dates[:i_train])].copy()
        val_df = df[df["prediction_date"].isin(dates[i_train:i_val])].copy()
        test_df = df[df["prediction_date"].isin(dates[i_val:])].copy()
        embargo_applied = False
        notes.append(
            "History span insufficient for full 90d embargo gaps between all 3 splits; used strict chronological date ordering without embargo."
        )

    return TemporalSplitResult(
        train_df=train_df,
        val_df=val_df,
        test_df=test_df,
        embargo_applied=embargo_applied,
        notes=notes,
    )


def _diagnostics_from_dataset(ds: DatasetBuildResult, failed_condition: str) -> dict[str, Any]:
    return {
        "failed_condition": failed_condition,
        "total_observations": ds.total_observations,
        "positive_observations": ds.positive_observations,
        "negative_observations": ds.negative_observations,
        "distinct_prediction_dates": len(ds.prediction_dates_used),
        "high_conf_bug_links": ds.high_conf_bug_links,
        "medium_conf_bug_links": ds.medium_conf_bug_links,
        "incomplete_windows_excluded": ds.incomplete_windows_excluded,
        "ambiguous_samples_excluded": ds.ambiguous_samples_excluded,
        "notes": ds.notes,
        "remediation": (
            "Ingest bug-rich repositories with GITHUB_TOKEN configured and rebuild Phase 2 traceability links so sufficient High-confidence positive labels exist."
        ),
    }


def train_predictive_models(
    db: Session,
    repos: list[Repository],
    horizon_days: int = 90,
    feature_window_days: int = 180,
    min_positives: int = 12,
) -> dict[str, Any]:
    """Build leakage-free dataset, check feasibility, train/compare models, and save winner."""
    t_start = time.perf_counter()
    ds = build_labeled_dataset(
        db=db,
        repos=repos,
        horizon_days=horizon_days,
        feature_window_days=feature_window_days,
    )
    if ds.total_observations < 40 or ds.positive_observations < min_positives:
        raise InsufficientTrainingDataError(
            (
                f"Insufficient confirmed bug-maintenance labels for supervised ML "
                f"(found {ds.positive_observations} positive observations across "
                f"{ds.total_observations} total; require >= {min_positives} positives and >= 40 total)."
            ),
            _diagnostics_from_dataset(ds, "insufficient_confirmed_positives"),
        )

    split = _temporal_split(ds.dataframe, horizon_days=horizon_days)
    for name, part in [("train", split.train_df), ("val", split.val_df), ("test", split.test_df)]:
        pos_part = int((part["target"] == 1).sum()) if not part.empty else 0
        if part.empty or pos_part < 1:
            raise InsufficientTrainingDataError(
                f"Temporal '{name}' split lacks positive labels (rows={len(part)}, positives={pos_part}).",
                _diagnostics_from_dataset(ds, f"empty_positives_in_{name}_split"),
            )

    x_train = split.train_df[FEATURE_COLUMNS].to_numpy(dtype=float)
    y_train = split.train_df["target"].to_numpy(dtype=int)
    x_val = split.val_df[FEATURE_COLUMNS].to_numpy(dtype=float)
    y_val = split.val_df["target"].to_numpy(dtype=int)
    x_test = split.test_df[FEATURE_COLUMNS].to_numpy(dtype=float)
    y_test = split.test_df["target"].to_numpy(dtype=int)

    pos_train = max(int(y_train.sum()), 1)
    neg_train = max(int((y_train == 0).sum()), 1)
    scale_pos = neg_train / pos_train

    candidates: dict[str, Any] = {
        "logistic_regression": Pipeline(
            [
                ("scaler", StandardScaler()),
                (
                    "clf",
                    LogisticRegression(
                        max_iter=1000, class_weight="balanced", random_state=42
                    ),
                ),
            ]
        ),
        "random_forest": RandomForestClassifier(
            n_estimators=120,
            max_depth=8,
            min_samples_leaf=3,
            class_weight="balanced_subsample",
            random_state=42,
            n_jobs=2,
        ),
        "hist_gradient_boosting": HistGradientBoostingClassifier(
            max_iter=120,
            max_depth=5,
            learning_rate=0.06,
            class_weight="balanced",
            random_state=42,
        ),
        "xgboost": XGBClassifier(
            n_estimators=120,
            max_depth=4,
            learning_rate=0.06,
            subsample=0.85,
            colsample_bytree=0.85,
            scale_pos_weight=scale_pos,
            eval_metric="logloss",
            random_state=42,
            n_jobs=2,
        ),
    }

    val_results: dict[str, dict[str, Any]] = {}
    test_results: dict[str, dict[str, Any]] = {}
    fitted_models: dict[str, Any] = {}

    # Simple Baselines
    base_rate = float(y_train.mean())
    val_results["baseline_majority"] = evaluate_predictions(
        y_val, np.full(len(y_val), base_rate, dtype=float)
    )
    test_results["baseline_majority"] = evaluate_predictions(
        y_test, np.full(len(y_test), base_rate, dtype=float)
    )

    bug_idx = FEATURE_COLUMNS.index("bug_fixes_180d")
    max_hist_bug = max(float(x_train[:, bug_idx].max()), 1.0)
    val_hist_prob = np.clip(x_val[:, bug_idx] / max_hist_bug, 0.0, 1.0)
    test_hist_prob = np.clip(x_test[:, bug_idx] / max_hist_bug, 0.0, 1.0)
    val_results["baseline_historical_bug_freq"] = evaluate_predictions(y_val, val_hist_prob)
    test_results["baseline_historical_bug_freq"] = evaluate_predictions(y_test, test_hist_prob)

    for algo_name, estimator in candidates.items():
        estimator.fit(x_train, y_train)
        fitted_models[algo_name] = estimator
        val_prob = estimator.predict_proba(x_val)[:, 1]
        test_prob = estimator.predict_proba(x_test)[:, 1]
        val_results[algo_name] = evaluate_predictions(y_val, val_prob)
        test_results[algo_name] = evaluate_predictions(y_test, test_prob)

    # Prefer simpler Logistic Regression unless tree ensemble beats its validation PR-AUC by >= 0.01
    lr_pr = val_results["logistic_regression"]["pr_auc"]
    best_algo = "logistic_regression"
    best_score = (lr_pr, val_results["logistic_regression"]["mcc"])
    for algo_name in ("random_forest", "hist_gradient_boosting", "xgboost"):
        pr = val_results[algo_name]["pr_auc"]
        mcc = val_results[algo_name]["mcc"]
        if pr >= lr_pr + 0.01 and (pr, mcc) > best_score:
            best_algo = algo_name
            best_score = (pr, mcc)

    winner = fitted_models[best_algo]
    bg_sample = x_train[:100]
    shap_summary = compute_shap_explanations(
        estimator=winner,
        algorithm=best_algo,
        x_background=bg_sample,
        x_eval=x_test[:100],
        feature_names=FEATURE_COLUMNS,
    )

    settings = get_settings()
    models_dir = settings.data_dir / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    version_tag = f"pm-{best_algo}-{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}"
    artifact_path = models_dir / f"{version_tag}.joblib"
    joblib.dump(
        {
            "version_tag": version_tag,
            "algorithm": best_algo,
            "feature_names": FEATURE_COLUMNS,
            "horizon_days": horizon_days,
            "feature_window_days": feature_window_days,
            "estimator": winner,
            "background_sample": bg_sample,
            "global_shap": shap_summary["global_importance"],
        },
        artifact_path,
    )

    db.execute(update(MLModelVersion).values(is_active=False))
    model_row = MLModelVersion(
        version_tag=version_tag,
        algorithm=best_algo,
        prediction_horizon_days=horizon_days,
        feature_window_days=feature_window_days,
        feature_names=FEATURE_COLUMNS,
        training_repo_ids=[r.id for r in repos],
        train_rows=len(split.train_df),
        val_rows=len(split.val_df),
        test_rows=len(split.test_df),
        positive_rate=round(ds.positive_observations / max(ds.total_observations, 1), 4),
        validation_metrics=val_results,
        test_metrics=test_results,
        artifact_path=str(artifact_path),
        is_active=True,
        notes="; ".join(ds.notes + split.notes),
    )
    db.add(model_row)
    db.flush()

    ds_hash = hashlib.sha256(
        f"{[r.id for r in repos]}|{ds.total_observations}|{ds.positive_observations}|{horizon_days}".encode()
    ).hexdigest()[:16]
    duration_s = round(time.perf_counter() - t_start, 3)
    db.add(
        ExperimentRun(
            run_name=version_tag,
            model_version_id=model_row.id,
            validation_strategy=(
                "chronological_with_90d_embargo"
                if split.embargo_applied
                else "chronological_no_embargo"
            ),
            dataset_hash=ds_hash,
            feature_definitions=FEATURE_COLUMNS,
            hyperparameters={
                "horizon_days": horizon_days,
                "feature_window_days": feature_window_days,
                "selected_algorithm": best_algo,
                "scale_pos_weight": round(scale_pos, 3),
            },
            metrics={
                "validation": val_results,
                "test": test_results,
                "global_shap_top5": shap_summary["global_importance"][:5],
            },
            duration_seconds=duration_s,
        )
    )
    db.commit()
    db.refresh(model_row)

    return {
        "model_version_id": model_row.id,
        "version_tag": version_tag,
        "selected_algorithm": best_algo,
        "prediction_horizon_days": horizon_days,
        "feature_window_days": feature_window_days,
        "embargo_applied": split.embargo_applied,
        "global_shap_importance": shap_summary["global_importance"],
        "dataset_summary": {
            "total_observations": ds.total_observations,
            "positive_observations": ds.positive_observations,
            "negative_observations": ds.negative_observations,
            "train_rows": len(split.train_df),
            "val_rows": len(split.val_df),
            "test_rows": len(split.test_df),
            "incomplete_windows_excluded": ds.incomplete_windows_excluded,
            "ambiguous_samples_excluded": ds.ambiguous_samples_excluded,
            "high_conf_bug_links": ds.high_conf_bug_links,
        },
        "validation_comparison": val_results,
        "test_comparison": test_results,
        "notes": ds.notes + split.notes,
    }
