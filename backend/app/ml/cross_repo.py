"""Leave-One-Project-Out (LOPO) cross-repository generalization evaluation."""

import hashlib
import time
from datetime import UTC, datetime
from typing import Any

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sqlalchemy import select
from sqlalchemy.orm import Session
from xgboost import XGBClassifier

from app.ml.dataset_builder import FEATURE_COLUMNS, build_labeled_dataset
from app.ml.trainer import InsufficientTrainingDataError, evaluate_predictions
from app.models.entities import CrossRepoEvaluation, ExperimentRun, Repository


def run_cross_repository_evaluation(
    db: Session,
    repos: list[Repository],
    horizon_days: int = 90,
    feature_window_days: int = 180,
) -> dict[str, Any]:
    """Evaluate cross-project generalization by holding out one repository at a time."""
    if len(repos) < 2:
        raise InsufficientTrainingDataError(
            "Cross-repository evaluation requires at least 2 ingested repositories.",
            {"repositories_provided": len(repos)},
        )

    t0 = time.perf_counter()
    per_repo_datasets = {}
    for repo in repos:
        ds = build_labeled_dataset(
            db=db,
            repos=[repo],
            horizon_days=horizon_days,
            feature_window_days=feature_window_days,
        )
        per_repo_datasets[repo.id] = ds

    total_pos = sum(ds.positive_observations for ds in per_repo_datasets.values())
    if total_pos < 8:
        raise InsufficientTrainingDataError(
            f"Insufficient confirmed bug-maintenance positives across repositories ({total_pos} total; need >= 8).",
            {
                "total_positives": total_pos,
                "per_repo": {
                    r.full_name: per_repo_datasets[r.id].positive_observations for r in repos
                },
            },
        )

    run_group_id = f"lopo-{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}"
    fold_results: list[dict[str, Any]] = []

    for test_repo in repos:
        test_ds = per_repo_datasets[test_repo.id]
        if test_ds.dataframe.empty:
            fold_results.append(
                {
                    "test_repo_id": test_repo.id,
                    "test_repo_name": test_repo.full_name,
                    "status": "skipped",
                    "reason": "No labeled historical observations for held-out repository.",
                }
            )
            continue

        train_dfs = [
            per_repo_datasets[r.id].dataframe
            for r in repos
            if r.id != test_repo.id and not per_repo_datasets[r.id].dataframe.empty
        ]
        if not train_dfs:
            continue

        import pandas as pd

        train_df = pd.concat(train_dfs, ignore_index=True)
        train_pos = int((train_df["target"] == 1).sum())
        if train_pos < 4:
            fold_results.append(
                {
                    "test_repo_id": test_repo.id,
                    "test_repo_name": test_repo.full_name,
                    "status": "skipped",
                    "reason": f"Other repositories combined only had {train_pos} positive samples (< 4).",
                }
            )
            continue

        x_train = train_df[FEATURE_COLUMNS].to_numpy(dtype=float)
        y_train = train_df["target"].to_numpy(dtype=int)
        x_test = test_ds.dataframe[FEATURE_COLUMNS].to_numpy(dtype=float)
        y_test = test_ds.dataframe["target"].to_numpy(dtype=int)
        scale_pos = max(int((y_train == 0).sum()), 1) / max(train_pos, 1)

        models = {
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
                n_estimators=100,
                max_depth=7,
                min_samples_leaf=3,
                class_weight="balanced_subsample",
                random_state=42,
                n_jobs=2,
            ),
            "hist_gradient_boosting": HistGradientBoostingClassifier(
                max_iter=100,
                max_depth=5,
                learning_rate=0.06,
                class_weight="balanced",
                random_state=42,
            ),
            "xgboost": XGBClassifier(
                n_estimators=100,
                max_depth=4,
                learning_rate=0.06,
                scale_pos_weight=scale_pos,
                eval_metric="logloss",
                random_state=42,
                n_jobs=2,
            ),
        }

        train_repo_ids = [r.id for r in repos if r.id != test_repo.id]
        algo_metrics: dict[str, dict[str, Any]] = {}
        fold_note = (
            "Held-out repository has 0 positive bug-fix events in observed windows; PR-AUC/ROC-AUC undefined."
            if test_ds.positive_observations == 0
            else "Evaluated on strictly held-out repository unseen during training."
        )

        for algo, est in models.items():
            est.fit(x_train, y_train)
            probs = est.predict_proba(x_test)[:, 1]
            metrics = evaluate_predictions(y_test, probs)
            algo_metrics[algo] = metrics
            db.add(
                CrossRepoEvaluation(
                    run_group_id=run_group_id,
                    train_repo_ids=train_repo_ids,
                    test_repo_id=test_repo.id,
                    algorithm=algo,
                    observations_count=len(y_test),
                    positive_rate=round(float(np.mean(y_test)), 4),
                    test_metrics=metrics,
                    notes=fold_note,
                )
            )

        fold_results.append(
            {
                "test_repo_id": test_repo.id,
                "test_repo_name": test_repo.full_name,
                "train_repo_ids": train_repo_ids,
                "status": "evaluated",
                "observations": len(y_test),
                "positives": test_ds.positive_observations,
                "positive_rate": round(test_ds.positive_observations / max(len(y_test), 1), 4),
                "notes": fold_note,
                "metrics_by_algorithm": algo_metrics,
            }
        )

    ds_hash = hashlib.sha256(
        f"lopo|{[r.id for r in repos]}|{total_pos}".encode()
    ).hexdigest()[:16]
    db.add(
        ExperimentRun(
            run_name=run_group_id,
            model_version_id=None,
            validation_strategy="cross_repository_lopo",
            dataset_hash=ds_hash,
            feature_definitions=FEATURE_COLUMNS,
            hyperparameters={"horizon_days": horizon_days, "feature_window_days": feature_window_days},
            metrics={"folds": fold_results},
            duration_seconds=round(time.perf_counter() - t0, 3),
        )
    )
    db.commit()

    return {
        "run_group_id": run_group_id,
        "validation_strategy": "leave_one_repository_out",
        "folds": fold_results,
    }


def list_cross_repo_evaluations(db: Session) -> list[dict[str, Any]]:
    """Return persisted cross-repository generalization records."""
    repos = {r.id: r.full_name for r in db.scalars(select(Repository)).all()}
    rows = db.scalars(
        select(CrossRepoEvaluation).order_by(CrossRepoEvaluation.id.desc()).limit(40)
    ).all()
    return [
        {
            "id": r.id,
            "run_group_id": r.run_group_id,
            "train_repo_names": [repos.get(rid, str(rid)) for rid in r.train_repo_ids],
            "test_repo_id": r.test_repo_id,
            "test_repo_name": repos.get(r.test_repo_id, str(r.test_repo_id)),
            "algorithm": r.algorithm,
            "observations_count": r.observations_count,
            "positive_rate": r.positive_rate,
            "test_metrics": r.test_metrics,
            "notes": r.notes,
            "evaluated_at": r.evaluated_at.isoformat(),
        }
        for r in rows
    ]
