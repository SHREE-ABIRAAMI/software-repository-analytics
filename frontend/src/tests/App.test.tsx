import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";

describe("RepoAnalytics Phase 1 Dashboard", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders health, validates URL, and switches to analytics & comparison views from API data", async () => {
    const mockFetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/health")) {
        return new Response(
          JSON.stringify({
            status: "ok",
            database: "connected",
            github: { authenticated: false, remaining: 50, limit: 60 },
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/repositories")) {
        return new Response(
          JSON.stringify([
            {
              id: 1,
              full_name: "pallets/click",
              url: "https://github.com/pallets/click",
              description: "Python composable command line interface toolkit",
              primary_language: "Python",
              license_spdx: "BSD-3-Clause",
              stars_count: 17856,
              forks_count: 1500,
              last_synced_at: "2026-12-01T17:00:00Z",
              commits_count: 3416,
              issues_count: 28,
              pull_requests_count: 100,
              releases_count: 30,
              contributors_count: 250,
              latest_job_status: "completed",
              latest_job_id: 1,
            },
            {
              id: 2,
              full_name: "encode/httpx",
              url: "https://github.com/encode/httpx",
              description: "A next generation HTTP client for Python.",
              primary_language: "Python",
              license_spdx: "BSD-3-Clause",
              stars_count: 15910,
              forks_count: 1100,
              last_synced_at: "2026-12-01T17:05:00Z",
              commits_count: 1529,
              issues_count: 13,
              pull_requests_count: 100,
              releases_count: 30,
              contributors_count: 180,
              latest_job_status: "completed",
              latest_job_id: 2,
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/repositories/validate")) {
        return new Response(
          JSON.stringify({
            valid: true,
            owner: "pallets",
            name: "click",
            full_name: "pallets/click",
            url: "https://github.com/pallets/click",
            description: "Python CLI toolkit",
            default_branch: "main",
            primary_language: "Python",
            license_spdx: "BSD-3-Clause",
            stars_count: 17856,
            forks_count: 1500,
            open_issues_count: 82,
            size_kb: 5573,
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/repositories/1/analytics")) {
        return new Response(
          JSON.stringify({
            repository: {
              id: 1,
              full_name: "pallets/click",
              url: "https://github.com/pallets/click",
              primary_language: "Python",
              license_spdx: "BSD-3-Clause",
              stars_count: 17856,
              forks_count: 1500,
              last_synced_at: "2026-12-01T17:00:00Z",
            },
            overview: {
              total_commits: 3416,
              total_insertions: 120000,
              total_deletions: 80000,
              total_churn: 200000,
              active_months: 150,
              active_commit_contributors: 250,
              total_stored_contributors: 260,
              total_issues: 28,
              total_pull_requests: 100,
              total_releases: 30,
              recent_commits_90d: 42,
              prior_commits_90d: 35,
              commit_trend_90d_pct: 20,
            },
            issue_analytics: {
              open_issues: 5,
              closed_issues: 23,
              bug_labeled_issues: 4,
              closure_rate_pct: 82.14,
              median_resolution_hours: 48.5,
              p90_resolution_hours: 240.0,
              top_labels: [{ label: "bug", count: 4 }],
            },
            pull_request_analytics: {
              open_backlog: 3,
              merged_prs: 46,
              closed_unmerged_prs: 51,
              merge_rate_pct: 47.42,
              median_merge_hours: 18.2,
              p90_merge_hours: 96.0,
            },
            release_analytics: {
              total_releases: 30,
              releases_per_year: 2.4,
              median_days_between_releases: 90,
              recent_releases: [
                {
                  tag_name: "8.1.8",
                  name: "8.1.8",
                  published_at: "2025-01-01T00:00:00Z",
                  is_prerelease: false,
                },
              ],
            },
            contributor_analytics: {
              active_commit_authors: 250,
              top_1_share_pct: 24.5,
              top_3_share_pct: 45.2,
              gini_coefficient: 0.72,
              top_contributors: [
                {
                  contributor_id: 1,
                  name: "davidism",
                  commits: 830,
                  share_pct: 24.5,
                  churn: 45000,
                },
              ],
            },
            monthly_trends: [
              {
                month: "2025-01",
                commits: 20,
                insertions: 500,
                deletions: 200,
                issues_opened: 3,
                issues_closed: 2,
                bug_issues_opened: 1,
                prs_opened: 4,
                prs_merged: 3,
                releases: 1,
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.includes("/analytics/compare")) {
        return new Response(
          JSON.stringify({
            repositories: [
              {
                repository_id: 1,
                full_name: "pallets/click",
                primary_language: "Python",
                raw_metrics: {
                  stars_count: 17856,
                  total_commits: 3416,
                  total_churn: 200000,
                  total_issues: 28,
                  total_pull_requests: 100,
                  total_releases: 30,
                  active_commit_authors: 250,
                  active_months: 150,
                },
                normalized_metrics: {
                  commits_per_month: 22.77,
                  commits_per_active_author: 13.66,
                  churn_per_commit: 58.55,
                  issue_closure_rate_pct: 82.14,
                  median_issue_resolution_hours: 48.5,
                  pr_merge_rate_pct: 47.42,
                  median_pr_merge_hours: 18.2,
                  open_pr_backlog_per_author: 0.01,
                  releases_per_year: 2.4,
                  top_3_contributor_share_pct: 45.2,
                  commit_gini: 0.72,
                },
                recent_monthly_commits: [],
              },
              {
                repository_id: 2,
                full_name: "encode/httpx",
                primary_language: "Python",
                raw_metrics: {
                  stars_count: 15910,
                  total_commits: 1529,
                  total_churn: 95000,
                  total_issues: 13,
                  total_pull_requests: 100,
                  total_releases: 30,
                  active_commit_authors: 180,
                  active_months: 90,
                },
                normalized_metrics: {
                  commits_per_month: 16.99,
                  commits_per_active_author: 8.49,
                  churn_per_commit: 62.13,
                  issue_closure_rate_pct: 76.92,
                  median_issue_resolution_hours: 36.0,
                  pr_merge_rate_pct: 33.0,
                  median_pr_merge_hours: 24.0,
                  open_pr_backlog_per_author: 0.02,
                  releases_per_year: 4.0,
                  top_3_contributor_share_pct: 51.0,
                  commit_gini: 0.68,
                },
                recent_monthly_commits: [],
              },
            ],
            normalization_notes: ["Commit and release counts are normalized by repository active age."],
          }),
          { status: 200 }
        );
      }
      if (url.includes("/static-analysis")) {
        return new Response(
          JSON.stringify({
            repository_id: 1,
            snapshot_trends: [
              {
                commit_sha: "abc1234",
                snapshot_at: "2025-01-01T00:00:00Z",
                files_analyzed: 12,
                total_sloc: 1800,
                avg_cc: 3.1,
                max_cc: 14.0,
                avg_maintainability_index: 68.5,
                max_nesting_depth: 4,
                fallback_parses: 0,
              },
            ],
            latest_files: [
              {
                file_path: "src/click/core.py",
                commit_sha: "abc1234",
                snapshot_at: "2025-01-01T00:00:00Z",
                analysis_tool: "radon+ast",
                loc: 900,
                sloc: 750,
                cyclomatic_complexity_avg: 4.2,
                cyclomatic_complexity_max: 14.0,
                maintainability_index: 54.0,
                function_count: 35,
                class_count: 5,
                max_function_loc: 80,
                max_nesting_depth: 4,
                import_count: 12,
                duplication_indicator: 0.02,
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.includes("/hotspots")) {
        return new Response(
          JSON.stringify({
            repository_id: 1,
            indicator_type: "heuristic_historical_index",
            disclaimer: "Heuristic historical indicator, not an ML prediction.",
            total_files_evaluated: 1,
            hotspots: [
              {
                file_path: "src/click/core.py",
                heuristic_hotspot_score: 72.5,
                change_count: 42,
                recent_changes_90d: 4,
                total_churn: 1200,
                additions: 800,
                deletions: 400,
                high_confidence_bug_fixes: 2,
                medium_confidence_bug_fixes: 0,
                bug_fix_references: [{ issue_number: 100, pr_number: 101, confidence: "high" }],
                contributor_count: 5,
                top_contributor_share_pct: 55.0,
                last_modified_at: "2025-01-01T00:00:00Z",
                static_metrics: {
                  commit_sha: "abc1234",
                  sloc: 750,
                  cyclomatic_complexity_avg: 4.2,
                  cyclomatic_complexity_max: 14.0,
                  maintainability_index: 54.0,
                  max_nesting_depth: 4,
                  function_count: 35,
                  import_count: 12,
                },
                monthly_history: [{ month: "2025-01", changes: 4, churn: 90 }],
                evidence: ["Modified in 42 commits (1,200 total lines churned)."],
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.includes("/traceability")) {
        return new Response(
          JSON.stringify({
            repository_id: 1,
            summary: {
              total_issues: 28,
              bug_labeled_issues: 4,
              total_pr_links: 1,
              direct_commit_links: 0,
              confidence_distribution: { high: 1, medium: 0, low: 0, rejected: 0 },
              audit_distribution: { unreviewed: 1, confirmed: 0, rejected: 0 },
              mapped_bug_issues: 1,
              unmapped_bug_issues: 3,
            },
            links: [
              {
                id: 99,
                issue_number: 100,
                issue_title: "Fix core option parsing",
                issue_labels: ["bug"],
                is_bug_issue: true,
                pr_number: 101,
                pr_title: "Fixes #100",
                pr_merged_at: "2025-01-01T00:00:00Z",
                commit_shas: ["abc1234"],
                modified_files: ["src/click/core.py"],
                modified_files_count: 1,
                confidence: "high",
                evidence: ["bug_labeled_issue", "closing_keyword_in_pr"],
                acceptance_reason: "Bug-labeled issue with merged PR and file evidence.",
                rejection_reason: null,
                audit_status: "unreviewed",
                audit_notes: null,
                ml_label_eligible: true,
              },
            ],
            direct_commit_links: [],
            unmapped_bug_issues_sample: [],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/ml/models")) {
        return new Response(
          JSON.stringify([
            {
              id: 1,
              version_tag: "pm-logistic_regression-20261201",
              algorithm: "logistic_regression",
              prediction_horizon_days: 90,
              feature_window_days: 180,
              feature_names: ["changes_180d", "bug_fixes_180d"],
              training_repo_ids: [1],
              train_rows: 120,
              val_rows: 40,
              test_rows: 40,
              positive_rate: 0.25,
              validation_metrics: {},
              test_metrics: {
                baseline_majority: {
                  n_samples: 40,
                  positives: 10,
                  positive_rate: 0.25,
                  precision: 0,
                  recall: 0,
                  f1: 0,
                  pr_auc: 0.25,
                  roc_auc: 0.5,
                  mcc: 0,
                  precision_at_5: 0.2,
                  precision_at_10: 0.2,
                  brier_score: 0.18,
                },
                logistic_regression: {
                  n_samples: 40,
                  positives: 10,
                  positive_rate: 0.25,
                  precision: 0.75,
                  recall: 0.6,
                  f1: 0.67,
                  pr_auc: 0.74,
                  roc_auc: 0.85,
                  mcc: 0.56,
                  precision_at_5: 0.8,
                  precision_at_10: 0.7,
                  brier_score: 0.12,
                },
              },
              is_active: true,
              notes: "Chronological split",
              created_at: "2026-12-01T18:00:00Z",
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/predictions")) {
        return new Response(
          JSON.stringify({
            repository_id: 1,
            repository_risk: {
              overall_risk_tier: "High",
              composite_score: 68.4,
              high_risk_modules: 1,
              medium_risk_modules: 2,
              low_risk_modules: 5,
              indicators: {},
              justification: ["Evaluated 8 modules: 1 high-risk."],
              assessed_at: "2026-12-01T18:05:00Z",
            },
            module_predictions: [
              {
                file_path: "src/click/core.py",
                risk_probability: 0.82,
                risk_tier: "high",
                prediction_date: "2026-11-16T17:03:40Z",
                horizon_days: 90,
                evidence: ["Trailing 180d activity: 22 commits."],
                shap_explanations: {
                  method: "shap.LinearExplainer",
                  causation_disclaimer: "Does not establish causation.",
                  top_contributors: [
                    {
                      feature: "bug_fixes_180d",
                      value: 3,
                      shap_value: 0.45,
                      direction: "increases_risk",
                    },
                  ],
                },
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/temporal-eval")) {
        return new Response(
          JSON.stringify({
            repository_id: 1,
            status_counts: {
              evaluated_positive: 4,
              evaluated_negative: 12,
              pending_incomplete_window: 8,
              excluded_ambiguous: 0,
            },
            aggregate_metrics: {
              n_samples: 16,
              positives: 4,
              positive_rate: 0.25,
              precision: 0.75,
              recall: 0.75,
              f1: 0.75,
              pr_auc: 0.81,
              roc_auc: 0.88,
              mcc: 0.67,
              precision_at_5: 0.8,
              precision_at_10: 0.4,
              brier_score: 0.11,
            },
            evaluations: [],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/monitoring/drift")) {
        return new Response(
          JSON.stringify([
            {
              id: 1,
              repository_id: 1,
              checked_at: "2026-12-01T18:10:00Z",
              overall_status: "healthy",
              drifted_features_count: 0,
              feature_drift: {
                changes_180d: {
                  psi: 0.04,
                  ks_stat: 0.11,
                  ks_pvalue: 0.72,
                  ref_mean: 4.2,
                  cur_mean: 4.5,
                  drifted: false,
                },
              },
              prediction_drift: {},
              data_quality_delta: {},
              alerts: [],
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/ml/cross-repo-eval")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/analytics/benchmark")) {
        return new Response(
          JSON.stringify({
            repositories: [],
            comparability_warnings: ["Normalized velocity is comparable across repos."],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/ml/experiments")) {
        return new Response(
          JSON.stringify([
            {
              id: 1,
              run_name: "pm-logistic_regression-20261201",
              model_version_id: 1,
              validation_strategy: "chronological_with_90d_embargo",
              dataset_hash: "deadbeef1234",
              feature_count: 24,
              hyperparameters: {},
              metrics: {},
              duration_seconds: 0.42,
              created_at: "2026-12-01T18:00:00Z",
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/anomalies")) {
        return new Response(
          JSON.stringify({
            anomalies: [
              {
                period_key: "2025-08",
                detector_method: "mad+isolation_forest",
                metric_name: "churn",
                observed_value: 8400,
                baseline_median: 920,
                anomaly_score: 5.2,
                severity: "high",
                description: "Unusual churn spike in 2025-08.",
              },
            ],
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });

    vi.stubGlobal("fetch", mockFetch);

    render(<App />);

    await waitFor(() => {
      expect(screen.getByText(/API: ok \(connected\)/i)).toBeInTheDocument();
      expect(screen.getByText("pallets/click")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Validate URL" }));
    await waitFor(() => {
      expect(screen.getByText(/Validated:/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Health Analytics" }));
    await waitFor(() => {
      expect(screen.getByText("3,416")).toBeInTheDocument();
      expect(screen.getAllByText(/8\.1\.8/).length).toBeGreaterThan(0);
    });

    fireEvent.click(screen.getByRole("button", { name: "Multi-Repo Comparison" }));
    await waitFor(() => {
      expect(screen.getByText("Scale-Normalized Indicators")).toBeInTheDocument();
      expect(screen.getByText("22.77")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Static Analysis & Hotspots" }));
    await waitFor(() => {
      expect(screen.getByText("72.5")).toBeInTheDocument();
      expect(screen.getAllByText(/src\/click\/core\.py/).length).toBeGreaterThan(0);
    });

    fireEvent.click(screen.getByRole("button", { name: "Issue-to-File Traceability" }));
    await waitFor(() => {
      expect(screen.getByText(/Fix core option parsing/)).toBeInTheDocument();
      expect(screen.getByText("high")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Predictive ML & Anomalies" }));
    await waitFor(() => {
      expect(screen.getByText(/pm-logistic_regression-20261201/)).toBeInTheDocument();
      expect(screen.getByText(/82\.0%/)).toBeInTheDocument();
      expect(screen.getByText(/Unusual churn spike in 2025-08/)).toBeInTheDocument();
      expect(screen.getByText(/Local SHAP Drivers/)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Eval, Drift & Benchmarking" }));
    await waitFor(() => {
      expect(screen.getByText("Temporal Prediction Outcome Evaluation")).toBeInTheDocument();
      expect(screen.getByText("0.81")).toBeInTheDocument();
      expect(screen.getByText("deadbeef1234")).toBeInTheDocument();
    });
  });
});
