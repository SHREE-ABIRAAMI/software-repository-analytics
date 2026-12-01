"""SHAP global and local prediction explainability utilities."""

from typing import Any

import numpy as np
import shap

CAUSATION_DISCLAIMER = (
    "SHAP feature attributions reflect statistical associations in the trained model output "
    "and do NOT automatically establish root-cause defect causation."
)


def _normalize_shap_array(raw: Any) -> np.ndarray:
    """Normalize SHAP output across binary classifiers into 2D (n_samples, n_features)."""
    if isinstance(raw, list):
        arr = np.asarray(raw[1] if len(raw) > 1 else raw[0], dtype=float)
    else:
        arr = np.asarray(raw, dtype=float)
    if arr.ndim == 3:
        # RandomForest / multi-class TreeExplainer shape (n_samples, n_features, n_classes)
        arr = arr[:, :, 1] if arr.shape[2] > 1 else arr[:, :, 0]
    return arr


def compute_shap_explanations(
    estimator: Any,
    algorithm: str,
    x_background: np.ndarray,
    x_eval: np.ndarray,
    feature_names: list[str],
    top_k: int = 6,
) -> dict[str, Any]:
    """Compute real SHAP local and global attributions tied to the trained estimator."""
    if len(x_eval) == 0:
        return {
            "method": "shap",
            "causation_disclaimer": CAUSATION_DISCLAIMER,
            "global_importance": [],
            "local_explanations": [],
        }

    bg = x_background[:100] if len(x_background) > 100 else x_background
    if len(bg) == 0:
        bg = x_eval[:50]

    method_used = "shap.TreeExplainer"
    if algorithm == "logistic_regression" and hasattr(estimator, "named_steps"):
        scaler = estimator.named_steps["scaler"]
        clf = estimator.named_steps["clf"]
        bg_scaled = scaler.transform(bg)
        eval_scaled = scaler.transform(x_eval)
        explainer = shap.LinearExplainer(clf, bg_scaled)
        shap_vals = _normalize_shap_array(explainer.shap_values(eval_scaled))
        method_used = "shap.LinearExplainer"
    elif algorithm in ("random_forest", "xgboost", "hist_gradient_boosting"):
        explainer = shap.TreeExplainer(estimator)
        shap_vals = _normalize_shap_array(
            explainer.shap_values(x_eval, check_additivity=False)
        )
    else:
        explainer = shap.KernelExplainer(
            lambda data: estimator.predict_proba(data)[:, 1], bg[:25]
        )
        shap_vals = _normalize_shap_array(explainer.shap_values(x_eval, nsamples=50))
        method_used = "shap.KernelExplainer"

    mean_abs = np.mean(np.abs(shap_vals), axis=0)
    global_importance = [
        {
            "feature": feature_names[idx],
            "mean_abs_shap": round(float(mean_abs[idx]), 5),
        }
        for idx in np.argsort(mean_abs)[::-1]
    ]

    local_explanations: list[dict[str, Any]] = []
    for row_idx in range(len(x_eval)):
        row_shap = shap_vals[row_idx]
        order = np.argsort(np.abs(row_shap))[::-1][:top_k]
        contributions = []
        for f_idx in order:
            s_val = float(row_shap[f_idx])
            contributions.append(
                {
                    "feature": feature_names[f_idx],
                    "value": round(float(x_eval[row_idx, f_idx]), 4),
                    "shap_value": round(s_val, 5),
                    "direction": "increases_risk" if s_val >= 0 else "decreases_risk",
                }
            )
        local_explanations.append(
            {
                "method": method_used,
                "top_contributors": contributions,
                "causation_disclaimer": CAUSATION_DISCLAIMER,
            }
        )

    return {
        "method": method_used,
        "causation_disclaimer": CAUSATION_DISCLAIMER,
        "global_importance": global_importance,
        "local_explanations": local_explanations,
    }
