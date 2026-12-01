export interface HealthResponse {
  status: string;
  database: string;
  github: {
    authenticated: boolean;
    limit?: number;
    remaining?: number;
    reset_at?: string;
    error?: string;
  };
}

export interface RepositoryValidateResponse {
  valid: boolean;
  owner: string;
  name: string;
  full_name: string;
  url: string;
  description: string | null;
  default_branch: string;
  primary_language: string | null;
  license_spdx: string | null;
  stars_count: number;
  forks_count: number;
  open_issues_count: number;
  size_kb: number;
}

export interface IngestResponse {
  repository_id: number;
  full_name: string;
  job_id: number;
  status: string;
  stage: string;
}

export interface RepositoryListItem {
  id: number;
  full_name: string;
  url: string;
  description: string | null;
  primary_language: string | null;
  license_spdx: string | null;
  stars_count: number;
  forks_count: number;
  last_synced_at: string | null;
  commits_count: number;
  issues_count: number;
  pull_requests_count: number;
  releases_count: number;
  contributors_count: number;
  latest_job_status: string | null;
  latest_job_id: number | null;
}

export interface IngestionJobRead {
  id: number;
  repository_id: number;
  status: string;
  stage: string;
  started_at: string;
  finished_at: string | null;
  cursor_state: Record<string, unknown>;
  records_processed: Record<string, number>;
  error_message: string | null;
}

export interface DataQualityReportRead {
  id: number;
  ingestion_job_id: number;
  repository_id: number;
  checked_at: string;
  total_records: number;
  commits_checked: number;
  issues_checked: number;
  prs_checked: number;
  missing_timestamps: number;
  missing_authors: number;
  duplicates_skipped: number;
  orphaned_references: number;
  prs_filtered_from_issues: number;
  warnings: string[];
  summary: {
    completeness_pct?: number;
    records_loaded?: Record<string, number>;
    releases_checked?: number;
  };
}

export interface MonthlyTrendPoint {
  month: string;
  commits: number;
  insertions: number;
  deletions: number;
  issues_opened: number;
  issues_closed: number;
  bug_issues_opened: number;
  prs_opened: number;
  prs_merged: number;
  releases: number;
}

export interface RepositoryAnalyticsResponse {
  repository: {
    id: number;
    full_name: string;
    url: string;
    primary_language: string | null;
    license_spdx: string | null;
    stars_count: number;
    forks_count: number;
    last_synced_at: string | null;
  };
  overview: {
    total_commits: number;
    total_insertions: number;
    total_deletions: number;
    total_churn: number;
    active_months: number;
    active_commit_contributors: number;
    total_stored_contributors: number;
    total_issues: number;
    total_pull_requests: number;
    total_releases: number;
    recent_commits_90d: number;
    prior_commits_90d: number;
    commit_trend_90d_pct: number | null;
  };
  issue_analytics: {
    open_issues: number;
    closed_issues: number;
    bug_labeled_issues: number;
    closure_rate_pct: number | null;
    median_resolution_hours: number | null;
    p90_resolution_hours: number | null;
    top_labels: { label: string; count: number }[];
  };
  pull_request_analytics: {
    open_backlog: number;
    merged_prs: number;
    closed_unmerged_prs: number;
    merge_rate_pct: number | null;
    median_merge_hours: number | null;
    p90_merge_hours: number | null;
  };
  release_analytics: {
    total_releases: number;
    releases_per_year: number;
    median_days_between_releases: number | null;
    recent_releases: {
      tag_name: string;
      name: string;
      published_at: string | null;
      is_prerelease: boolean;
    }[];
  };
  contributor_analytics: {
    active_commit_authors: number;
    top_1_share_pct: number;
    top_3_share_pct: number;
    gini_coefficient: number;
    top_contributors: {
      contributor_id: number;
      name: string;
      commits: number;
      share_pct: number;
      churn: number;
    }[];
  };
  monthly_trends: MonthlyTrendPoint[];
}

export interface ComparisonRepoItem {
  repository_id: number;
  full_name: string;
  primary_language: string | null;
  raw_metrics: {
    stars_count: number;
    total_commits: number;
    total_churn: number;
    total_issues: number;
    total_pull_requests: number;
    total_releases: number;
    active_commit_authors: number;
    active_months: number;
  };
  normalized_metrics: {
    commits_per_month: number;
    commits_per_active_author: number;
    churn_per_commit: number;
    issue_closure_rate_pct: number | null;
    median_issue_resolution_hours: number | null;
    pr_merge_rate_pct: number | null;
    median_pr_merge_hours: number | null;
    open_pr_backlog_per_author: number;
    releases_per_year: number;
    top_3_contributor_share_pct: number;
    commit_gini: number;
  };
  recent_monthly_commits: MonthlyTrendPoint[];
}

export interface ComparisonResponse {
  repositories: ComparisonRepoItem[];
  normalization_notes: string[];
}

export interface SnapshotTrendPoint {
  commit_sha: string;
  snapshot_at: string | null;
  files_analyzed: number;
  total_sloc: number;
  avg_cc: number;
  max_cc: number;
  avg_maintainability_index: number | null;
  max_nesting_depth: number;
  fallback_parses: number;
}

export interface SnapshotFileMetric {
  file_path: string;
  commit_sha: string;
  snapshot_at: string | null;
  analysis_tool: string;
  loc: number;
  sloc: number;
  cyclomatic_complexity_avg: number;
  cyclomatic_complexity_max: number;
  maintainability_index: number | null;
  function_count: number;
  class_count: number;
  max_function_loc: number;
  max_nesting_depth: number;
  import_count: number;
  duplication_indicator: number;
}

export interface StaticAnalysisResponse {
  repository_id: number;
  snapshot_trends: SnapshotTrendPoint[];
  latest_files: SnapshotFileMetric[];
}

export interface HotspotItem {
  file_path: string;
  heuristic_hotspot_score: number;
  change_count: number;
  recent_changes_90d: number;
  total_churn: number;
  additions: number;
  deletions: number;
  high_confidence_bug_fixes: number;
  medium_confidence_bug_fixes: number;
  bug_fix_references: { issue_number: number; pr_number: number; confidence: string }[];
  contributor_count: number;
  top_contributor_share_pct: number;
  last_modified_at: string | null;
  static_metrics: {
    commit_sha: string;
    sloc: number;
    cyclomatic_complexity_avg: number;
    cyclomatic_complexity_max: number;
    maintainability_index: number | null;
    max_nesting_depth: number;
    function_count: number;
    import_count: number;
  } | null;
  monthly_history: { month: string; changes: number; churn: number }[];
  evidence: string[];
}

export interface HotspotsResponse {
  repository_id: number;
  indicator_type: string;
  disclaimer: string;
  total_files_evaluated?: number;
  hotspots: HotspotItem[];
}

export interface TraceabilityLinkItem {
  id: number;
  issue_number: number;
  issue_title: string;
  issue_labels: string[];
  is_bug_issue: boolean;
  pr_number: number;
  pr_title: string;
  pr_merged_at: string | null;
  commit_shas: string[];
  modified_files: string[];
  modified_files_count: number;
  confidence: "high" | "medium" | "low" | "rejected";
  evidence: string[];
  acceptance_reason: string | null;
  rejection_reason: string | null;
  audit_status: "unreviewed" | "confirmed" | "rejected";
  audit_notes: string | null;
  ml_label_eligible: boolean;
}

export interface TraceabilityReportResponse {
  repository_id: number;
  summary: {
    total_issues: number;
    bug_labeled_issues: number;
    total_pr_links: number;
    direct_commit_links: number;
    confidence_distribution: Record<string, number>;
    audit_distribution: Record<string, number>;
    mapped_bug_issues: number;
    unmapped_bug_issues: number;
  };
  links: TraceabilityLinkItem[];
  direct_commit_links: {
    id: number;
    issue_number: number | null;
    commit_sha: string | null;
    commit_message: string | null;
    is_bug_issue: boolean;
    confidence: string;
    evidence: string[];
  }[];
  unmapped_bug_issues_sample: {
    issue_number: number;
    title: string;
    state: string;
    labels: string[];
    created_at: string;
  }[];
}

export interface EvalMetrics {
  n_samples: number;
  positives: number;
  positive_rate: number;
  precision: number;
  recall: number;
  f1: number;
  pr_auc: number;
  roc_auc: number | null;
  mcc: number;
  precision_at_5: number | null;
  precision_at_10: number | null;
  brier_score: number;
}

export interface MLModelVersionRead {
  id: number;
  version_tag: string;
  algorithm: string;
  prediction_horizon_days: number;
  feature_window_days: number;
  feature_names: string[];
  training_repo_ids: number[];
  train_rows: number;
  val_rows: number;
  test_rows: number;
  positive_rate: number;
  validation_metrics: Record<string, EvalMetrics>;
  test_metrics: Record<string, EvalMetrics>;
  is_active: boolean;
  notes: string | null;
  created_at: string;
}

export interface ShapContribution {
  feature: string;
  value: number;
  shap_value: number;
  direction: "increases_risk" | "decreases_risk";
}

export interface ShapExplanationPayload {
  method: string;
  top_contributors: ShapContribution[];
  causation_disclaimer: string;
  global_importance?: { feature: string; mean_abs_shap: number }[];
  related_bug_refs?: {
    issue_number: number | null;
    pr_number: number;
    confidence: string;
    merged_at: string;
  }[];
}

export interface ModulePredictionItem {
  id?: number;
  file_path: string;
  risk_probability: number;
  risk_tier: "high" | "medium" | "low";
  prediction_date: string;
  horizon_days: number;
  evidence: string[];
  feature_snapshot?: Record<string, number>;
  shap_explanations?: ShapExplanationPayload;
}

export interface RepositoryRiskSummary {
  overall_risk_tier: "High" | "Medium" | "Low";
  composite_score: number;
  high_risk_modules: number;
  medium_risk_modules: number;
  low_risk_modules: number;
  indicators: Record<string, number>;
  justification: string[];
  assessed_at: string;
}

export interface RepositoryPredictionsResponse {
  repository_id: number;
  model_version?: {
    id: number;
    version_tag: string;
    algorithm: string;
    horizon_days: number;
  } | null;
  repository_risk: RepositoryRiskSummary | null;
  module_predictions: ModulePredictionItem[];
  assessment_history?: {
    id: number;
    assessed_at: string;
    overall_risk_tier: string;
    composite_score: number;
    high_risk_modules: number;
    medium_risk_modules: number;
    low_risk_modules: number;
  }[];
}

export interface AnomalyItem {
  id?: number;
  period_key: string;
  detector_method: string;
  metric_name: string;
  observed_value: number;
  baseline_median: number;
  anomaly_score: number;
  severity: "high" | "medium";
  description: string;
}

export interface TemporalEvalResponse {
  repository_id: number;
  observation_end?: string;
  status_counts: Record<string, number>;
  aggregate_metrics?: EvalMetrics | null;
  performance_trend?: ({ prediction_date: string } & EvalMetrics)[];
  evaluations: {
    file_path: string;
    prediction_date: string;
    window_end_date: string;
    horizon_days: number;
    predicted_prob: number;
    predicted_tier: string;
    evaluation_status: string;
    actual_outcome: number | null;
    correct: boolean | null;
    linked_bug_issues: number[];
  }[];
}

export interface DriftReportRead {
  id: number;
  repository_id: number;
  checked_at: string;
  overall_status: string;
  drifted_features_count: number;
  feature_drift: Record<
    string,
    {
      psi: number;
      ks_stat: number;
      ks_pvalue: number;
      ref_mean: number;
      cur_mean: number;
      drifted: boolean;
    }
  >;
  prediction_drift: Record<string, unknown>;
  data_quality_delta: Record<string, unknown>;
  alerts: string[];
}

export interface CrossRepoEvalRecord {
  id: number;
  run_group_id: string;
  train_repo_names: string[];
  test_repo_id: number;
  test_repo_name: string;
  algorithm: string;
  observations_count: number;
  positive_rate: number;
  test_metrics: EvalMetrics;
  notes: string | null;
  evaluated_at: string;
}

export interface BenchmarkResponse {
  repositories: {
    repository_id: number;
    full_name: string;
    primary_language: string | null;
    maintenance_activity: Record<string, number | null>;
    process_health: Record<string, number | null>;
    code_and_hotspots: {
      latest_avg_cc: number | null;
      latest_max_cc: number | null;
      latest_avg_mi: number | null;
      high_heuristic_hotspots: number;
      top_hotspot_file: string | null;
      top_hotspot_score: number | null;
    };
    predictive_risk: {
      overall_risk_tier: string;
      composite_score: number;
      high_risk_modules: number;
    } | null;
    cross_repo_model_perf: {
      algorithm: string;
      pr_auc: number | null;
      mcc: number | null;
      positive_rate: number;
    } | null;
  }[];
  comparability_warnings: string[];
}

export interface ExperimentRunRead {
  id: number;
  run_name: string;
  model_version_id: number | null;
  validation_strategy: string;
  dataset_hash: string;
  feature_count: number;
  hyperparameters: Record<string, unknown>;
  metrics: Record<string, unknown>;
  duration_seconds: number;
  created_at: string;
}




