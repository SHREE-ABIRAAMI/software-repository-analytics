# Phase 3 Prediction Target, Leakage Prevention, and Feature Specification

## 1. Prediction Objective & Horizon

- **Observation Unit:** One Python source file (`file_path`) in a repository evaluated at a historical `prediction_date` ($t_k$).
- **Future Prediction Window:** **90 days** — $(t_k, t_k + 90\text{ days}]$.
  - *Justification:* Pilot repositories publish releases roughly every 3–6 months while individual bug PRs merge within days. A 90-day horizon captures quarterly maintenance cycles and yields denser positive rates per file-window than 7–30 day windows while remaining actionable for release planning.
- **Qualifying Positive Event (`y = 1`):**
  - File `f` appears in the `modified_files` of at least one **High-confidence** (and not manually `rejected`) bug-labeled `Issue -> PR -> Commit -> File` link whose PR `merged_at` falls strictly inside $(t_k, t_k + 90\text{ days}]$.
- **Clean Negative (`y = 0`):**
  - File `f` existed at or before $t_k$, the entire future window $(t_k, t_k + 90\text{ days}]$ is **fully observed** ($t_k + 90\text{d} \le t_{\text{obs\_end}}$), and no High-confidence or Medium-confidence bug-fix PR touched `f` in $(t_k, t_k + 90\text{ days}]$.
- **Exclusion Rules (Label Integrity):**
  1. Any $t_k$ with an **incomplete future window** ($t_k + 90\text{d} > t_{\text{obs\_end}}$) is excluded from labeled training/evaluation (never labeled `0`).
  2. `low` and `rejected` traceability links are never used as positive labels.
  3. Files touched only by `medium` confidence bug links in $(t_k, t_k + 90\text{d}]$ (and no `high` link) are omitted from that window's binary label set rather than forced to `0` or `1`.
- **Feasibility Gate:** Supervised model training requires sufficient positive observations (default minimum: `15` positive `(file, t_k)` samples and `>= 2` distinct chronological windows containing positives). If unmet, the trainer aborts cleanly and reports the exact feasibility deficit rather than fabricating labels or accuracy.

---

## 2. Leakage-Free Historical Features (Strictly $\le t_k$)

All features are computed exclusively from commits (`authored_at <= t_k`), merged PRs (`merged_at <= t_k`), and static snapshots (`snapshot_at <= t_k`):

| Feature | Definition | Source |
|---|---|---|
| `changes_30d`, `changes_90d`, `changes_180d` | Commit touches in trailing 30/90/180 days up to $t_k$ | `commits` + `changed_files` |
| `total_changes_to_date` | Cumulative commit touches $\le t_k$ | `commits` + `changed_files` |
| `churn_90d`, `churn_180d` | Additions + deletions in trailing 90/180 days $\le t_k$ | `changed_files` |
| `avg_churn_per_change_180d` | Mean churn per commit in trailing 180d | `changed_files` |
| `bug_fixes_90d`, `bug_fixes_180d`, `total_bug_fixes_to_date` | Count of High-confidence bug-fix PRs touching the file with `merged_at <= t_k` | `issue_pr_links` + `pull_requests` |
| `issue_linked_changes_180d` | Any merged PR-linked issue changes (bug or non-bug) in trailing 180d | `issue_pr_links` |
| `contributors_180d`, `top_contributor_share_180d` | Distinct commit authors and max author commit share in trailing 180d | `commits` |
| `days_since_last_change`, `file_age_days` | Recency and tenure in days as of $t_k$ | `commits` |
| `relative_change_ratio_180d`, `relative_churn_ratio_180d` | File's share of repository-wide 180d changes/churn (cross-repo scale normalization) | `commits` + `changed_files` |
| `has_static_snapshot`, `latest_sloc`, `latest_cc_max`, `latest_cc_avg`, `latest_max_nesting`, `latest_mi`, `latest_import_count` | Metrics from latest `FileSnapshotMetric` with `snapshot_at <= t_k` (0-imputed with explicit `has_static_snapshot=0` flag if absent) | `file_snapshot_metrics` |

---

## 3. Temporal Validation & Model Selection

- **Chronological Split with Horizon Embargo:**
  - Prediction dates $t_0 < t_1 < \dots < t_m$ are split chronologically into Train / Validation / Test.
  - Adjacent splits are separated by at least `horizon_days` (`90d`) whenever repository span allows, preventing overlapping 90-day future outcome windows from leaking across splits.
- **Baselines:** Majority-class predictor & Historical Bug-Fix Frequency ranking (`bug_fixes_180d`).
- **Models Evaluated:** Logistic Regression (`class_weight="balanced"`), Random Forest (`class_weight="balanced_subsample"`), and XGBoost Classifier (`scale_pos_weight`).
- **Primary Metrics:** PR-AUC, ROC-AUC, F1, Precision, Recall, MCC, Precision@5 / Precision@10, and Brier Score (probability calibration).

---

## 4. Repository-Level Risk & Anomaly Detection Distinction

- **Repository Risk Assessment:** Aggregates active module predictions (`high_risk_count`, `medium_risk_count`, `low_risk_count`, top-5 mean probability) with repository-wide open issues, open PR backlog, 90d commit trend, and recent anomalies into a documented composite risk tier (`High` / `Medium` / `Low`) — explicitly **not** a calibrated probability of repository failure.
- **Anomaly Detection (`app/anomaly/detector.py`):** Evaluates monthly repository activity vectors (`commits`, `churn`, `bug_issues_opened`, `prs_opened`, `active_authors`) using **Modified Z-Score (MAD)** and **Isolation Forest** to detect unusual historical spikes or sudden drops, kept strictly separate from future bug-maintenance prediction.

