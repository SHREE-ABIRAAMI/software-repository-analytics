"""Temporal post-window prediction evaluation against actual future outcomes."""

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.ml.dataset_builder import (
    FEATURE_COLUMNS,
    compute_features_at_date,
    load_repo_history_bundle,
)
from app.ml.predictor import _risk_tier
from app.ml.trainer import evaluate_predictions
from app.models.entities import (
    Issue,
    MLModelVersion,
    ModulePrediction,
    Repository,
    TemporalOutcomeEvaluation,
)


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def evaluate_temporal_outcomes(
    db: Session,
    repo: Repository,
    backtest_if_pending: bool = True,
) -> dict[str, Any]:
    """Compare stored (and optional historical backtest) predictions vs future outcomes."""
    history = load_repo_history_bundle(db, repo)
    obs_end = history.observation_end_at or datetime.now(UTC)
    issues_num_by_id = {
        i.id: i.number
        for i in db.scalars(select(Issue).where(Issue.repository_id == repo.id)).all()
    }

    stored_preds = db.scalars(
        select(ModulePrediction)
        .where(ModulePrediction.repository_id == repo.id)
        .order_by(ModulePrediction.prediction_date.desc())
    ).all()

    db.execute(
        delete(TemporalOutcomeEvaluation).where(
            TemporalOutcomeEvaluation.repository_id == repo.id
        )
    )

    records_to_eval: list[dict[str, Any]] = []
    for p in stored_preds:
        p_dt = _utc(p.prediction_date)
        assert p_dt is not None
        records_to_eval.append(
            {
                "module_prediction_id": p.id,
                "model_version_id": p.model_version_id,
                "file_path": p.file_path,
                "prediction_date": p_dt,
                "horizon_days": p.horizon_days,
                "predicted_prob": p.risk_probability,
                "predicted_tier": p.risk_tier,
                "source": "stored_prediction",
            }
        )

    # Also generate historical completed-window backtest evaluations using active model
    active_model = db.scalar(
        select(MLModelVersion)
        .where(MLModelVersion.is_active.is_(True))
        .order_by(MLModelVersion.id.desc())
    )
    if (
        backtest_if_pending
        and active_model is not None
        and history.first_commit_at is not None
        and Path(active_model.artifact_path).exists()
    ):
        bundle_obj = joblib.load(active_model.artifact_path)
        estimator = bundle_obj["estimator"]
        f_names = bundle_obj.get("feature_names") or FEATURE_COLUMNS
        horizon = active_model.prediction_horizon_days
        latest_complete = obs_end - timedelta(days=horizon)
        start_grid = history.first_commit_at + timedelta(days=90)
        if latest_complete >= start_grid:
            # Pick up to 3 completed historical dates spaced across observed history
            span_days = (latest_complete - start_grid).days
            offsets = sorted({0, span_days // 2, span_days}) if span_days > 30 else [0]
            existing_keys = {
                (r["file_path"], r["prediction_date"].date().isoformat())
                for r in records_to_eval
            }
            for off in offsets:
                t_bt = start_grid + timedelta(days=off)
                f_rows = compute_features_at_date(
                    history, as_of_date=t_bt, feature_window_days=active_model.feature_window_days
                )
                if not f_rows:
                    continue
                x_bt = pd.DataFrame(f_rows)[f_names].to_numpy(dtype=float)
                probs = estimator.predict_proba(x_bt)[:, 1]
                for row, prob in zip(f_rows, probs, strict=True):
                    key = (row["file_path"], t_bt.date().isoformat())
                    if key in existing_keys:
                        continue
                    pr_val = round(float(prob), 4)
                    records_to_eval.append(
                        {
                            "module_prediction_id": None,
                            "model_version_id": active_model.id,
                            "file_path": row["file_path"],
                            "prediction_date": t_bt,
                            "horizon_days": horizon,
                            "predicted_prob": pr_val,
                            "predicted_tier": _risk_tier(pr_val),
                            "source": "historical_backtest",
                        }
                    )

    now = datetime.now(UTC)
    counts = {
        "evaluated_positive": 0,
        "evaluated_negative": 0,
        "pending_incomplete_window": 0,
        "excluded_ambiguous": 0,
    }
    by_date_eval: dict[str, list[tuple[int, float]]] = defaultdict(list)
    y_true_all: list[int] = []
    y_prob_all: list[float] = []
    eval_items: list[dict[str, Any]] = []

    for rec in records_to_eval:
        p_dt = rec["prediction_date"]
        win_end = p_dt + timedelta(days=rec["horizon_days"])
        if win_end > obs_end:
            status_val = "pending_incomplete_window"
            actual = None
            correct = None
            bug_issues: list[int] = []
        else:
            future_bugs = [
                ev
                for ev in history.bug_events_by_file.get(rec["file_path"], [])
                if p_dt < ev[0] <= win_end
            ]
            high_bugs = [ev for ev in future_bugs if ev[1] == "high"]
            med_bugs = [ev for ev in future_bugs if ev[1] == "medium"]
            if high_bugs:
                status_val = "evaluated_positive"
                actual = 1
                correct = rec["predicted_prob"] >= 0.5
                bug_issues = sorted(
                    {issues_num_by_id[ev[2]] for ev in high_bugs if ev[2] in issues_num_by_id}
                )
            elif med_bugs:
                status_val = "excluded_ambiguous"
                actual = None
                correct = None
                bug_issues = []
            else:
                status_val = "evaluated_negative"
                actual = 0
                correct = rec["predicted_prob"] < 0.5
                bug_issues = []

        counts[status_val] += 1
        if actual is not None:
            y_true_all.append(actual)
            y_prob_all.append(rec["predicted_prob"])
            by_date_eval[p_dt.date().isoformat()].append((actual, rec["predicted_prob"]))

        row_obj = TemporalOutcomeEvaluation(
            repository_id=repo.id,
            model_version_id=rec["model_version_id"],
            module_prediction_id=rec["module_prediction_id"],
            file_path=rec["file_path"],
            prediction_date=p_dt,
            window_end_date=win_end,
            horizon_days=rec["horizon_days"],
            predicted_prob=rec["predicted_prob"],
            predicted_tier=rec["predicted_tier"],
            evaluation_status=status_val,
            actual_outcome=actual,
            correct=correct,
            linked_bug_issues=bug_issues,
            evaluated_at=now,
        )
        db.add(row_obj)
        eval_items.append(
            {
                "file_path": rec["file_path"],
                "prediction_date": p_dt.date().isoformat(),
                "window_end_date": win_end.date().isoformat(),
                "horizon_days": rec["horizon_days"],
                "predicted_prob": rec["predicted_prob"],
                "predicted_tier": rec["predicted_tier"],
                "evaluation_status": status_val,
                "actual_outcome": actual,
                "correct": correct,
                "linked_bug_issues": bug_issues,
                "source": rec["source"],
            }
        )

    db.commit()

    aggregate_metrics = (
        evaluate_predictions(
            np.asarray(y_true_all, dtype=int), np.asarray(y_prob_all, dtype=float)
        )
        if y_true_all
        else None
    )
    trend_by_date = []
    for d_key in sorted(by_date_eval.keys()):
        pairs = by_date_eval[d_key]
        yt = np.asarray([p[0] for p in pairs], dtype=int)
        yp = np.asarray([p[1] for p in pairs], dtype=float)
        trend_by_date.append({"prediction_date": d_key, **evaluate_predictions(yt, yp)})

    return {
        "repository_id": repo.id,
        "observation_end": obs_end.isoformat(),
        "status_counts": counts,
        "aggregate_metrics": aggregate_metrics,
        "performance_trend": trend_by_date,
        "evaluations": sorted(
            eval_items, key=lambda x: (x["prediction_date"], x["predicted_prob"]), reverse=True
        )[:100],
    }
