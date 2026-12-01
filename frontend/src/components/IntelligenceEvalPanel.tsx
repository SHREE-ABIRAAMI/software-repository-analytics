import type {
  BenchmarkResponse,
  CrossRepoEvalRecord,
  DriftReportRead,
  ExperimentRunRead,
  RepositoryListItem,
  TemporalEvalResponse,
} from "../types/api";

interface Props {
  repositories: RepositoryListItem[];
  selectedRepoId: number | null;
  onSelectRepo: (id: number) => void;
  temporalEval: TemporalEvalResponse | null;
  driftReports: DriftReportRead[];
  crossRepoEvals: CrossRepoEvalRecord[];
  benchmark: BenchmarkResponse | null;
  experiments: ExperimentRunRead[];
  onRunTemporalEval: () => Promise<void>;
  onRunDriftCheck: () => Promise<void>;
  onRunCrossRepoEval: () => Promise<void>;
  busyAction: string | null;
  error: string | null;
}

export function IntelligenceEvalPanel({
  repositories,
  selectedRepoId,
  onSelectRepo,
  temporalEval,
  driftReports,
  crossRepoEvals,
  benchmark,
  experiments,
  onRunTemporalEval,
  onRunDriftCheck,
  onRunCrossRepoEval,
  busyAction,
  error,
}: Props) {
  if (repositories.length === 0) {
    return (
      <div className="card">
        <h2>Explainability, Temporal Evaluation & Drift Monitoring</h2>
        <p className="muted">Ingest repositories first to run temporal evaluation and monitoring.</p>
      </div>
    );
  }

  const latestDrift = driftReports[0] ?? null;

  return (
    <div>
      <div className="card">
        <div className="form-row" style={{ justifyContent: "space-between" }}>
          <h2 style={{ margin: 0 }}>Temporal Evaluation, Drift Monitoring & Cross-Repo Generalization</h2>
          <div className="form-row">
            <select
              aria-label="Select repository for evaluation and monitoring"
              value={selectedRepoId ?? ""}
              onChange={(e) => onSelectRepo(Number(e.target.value))}
            >
              {repositories.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.full_name}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="btn btn-primary"
              disabled={busyAction !== null}
              onClick={onRunTemporalEval}
            >
              {busyAction === "temporal" ? "Evaluating..." : "Run Temporal Outcome Eval"}
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={busyAction !== null}
              onClick={onRunDriftCheck}
            >
              {busyAction === "drift" ? "Checking Drift..." : "Check Data/Model Drift"}
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={busyAction !== null}
              onClick={onRunCrossRepoEval}
            >
              {busyAction === "cross" ? "Evaluating LOPO..." : "Run Cross-Repo LOPO Eval"}
            </button>
          </div>
        </div>
        {error && <div className="alert err">{error}</div>}
      </div>

      {temporalEval && (
        <div className="card">
          <h3>Temporal Prediction Outcome Evaluation</h3>
          <div className="grid-4">
            <div className="kpi">
              <div className="kpi-label">Evaluated Positives / Negatives</div>
              <div className="kpi-val">
                {temporalEval.status_counts.evaluated_positive ?? 0} /{" "}
                {temporalEval.status_counts.evaluated_negative ?? 0}
              </div>
              <div className="kpi-sub">Completed future observation windows</div>
            </div>
            <div className="kpi">
              <div className="kpi-label">Pending Incomplete Windows</div>
              <div className="kpi-val">
                {temporalEval.status_counts.pending_incomplete_window ?? 0}
              </div>
              <div className="kpi-sub">Excluded from negative outcome evaluation</div>
            </div>
            <div className="kpi">
              <div className="kpi-label">Realized PR-AUC</div>
              <div className="kpi-val">{temporalEval.aggregate_metrics?.pr_auc ?? "—"}</div>
              <div className="kpi-sub">
                F1: {temporalEval.aggregate_metrics?.f1 ?? "—"} · MCC:{" "}
                {temporalEval.aggregate_metrics?.mcc ?? "—"}
              </div>
            </div>
            <div className="kpi">
              <div className="kpi-label">Excluded Ambiguous</div>
              <div className="kpi-val">{temporalEval.status_counts.excluded_ambiguous ?? 0}</div>
              <div className="kpi-sub">Medium-only unconfirmed windows</div>
            </div>
          </div>

          {temporalEval.evaluations.length > 0 && (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>File</th>
                    <th>Prediction Date</th>
                    <th>Window End</th>
                    <th>Predicted</th>
                    <th>Status</th>
                    <th>Actual Outcome</th>
                    <th>Correct</th>
                  </tr>
                </thead>
                <tbody>
                  {temporalEval.evaluations.slice(0, 20).map((ev, i) => (
                    <tr key={`${ev.file_path}-${ev.prediction_date}-${i}`}>
                      <td>
                        <code>{ev.file_path}</code>
                      </td>
                      <td>{ev.prediction_date}</td>
                      <td>{ev.window_end_date}</td>
                      <td>
                        {(ev.predicted_prob * 100).toFixed(1)}% ({ev.predicted_tier})
                      </td>
                      <td>
                        <span className="badge">{ev.evaluation_status}</span>
                      </td>
                      <td>{ev.actual_outcome === null ? "pending/excl" : ev.actual_outcome}</td>
                      <td>
                        {ev.correct === null ? "—" : ev.correct ? "Yes" : "No"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {latestDrift && (
        <div className="card">
          <h3>
            Data & Model Drift Monitoring — Status:{" "}
            <span
              className={`badge ${
                latestDrift.overall_status === "healthy"
                  ? "completed"
                  : latestDrift.overall_status === "warning"
                    ? "partial"
                    : "failed"
              }`}
            >
              {latestDrift.overall_status}
            </span>
          </h3>
          {latestDrift.alerts.length > 0 && (
            <div className="alert warn" style={{ marginBottom: 12 }}>
              <strong>Monitoring Alerts:</strong>
              <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
                {latestDrift.alerts.map((a, i) => (
                  <li key={i}>{a}</li>
                ))}
              </ul>
            </div>
          )}
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Feature</th>
                  <th>PSI</th>
                  <th>KS Stat (p-value)</th>
                  <th>Reference Mean</th>
                  <th>Current Mean</th>
                  <th>Drifted</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(latestDrift.feature_drift || {}).map(([feat, d]) => (
                  <tr key={feat}>
                    <td>
                      <code>{feat}</code>
                    </td>
                    <td>{d.psi}</td>
                    <td>
                      {d.ks_stat} (p={d.ks_pvalue})
                    </td>
                    <td>{d.ref_mean}</td>
                    <td>{d.cur_mean}</td>
                    <td>
                      <span className={`badge ${d.drifted ? "failed" : "completed"}`}>
                        {d.drifted ? "drifted" : "stable"}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {benchmark && benchmark.repositories.length > 0 && (
        <div className="card">
          <h3>Multi-Repository Maintenance Benchmarking</h3>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Repository</th>
                  <th>Commits/Mo</th>
                  <th>Bug Issues</th>
                  <th>Avg / Max CC</th>
                  <th>Top Hotspot</th>
                  <th>Predicted Risk</th>
                  <th>LOPO PR-AUC</th>
                </tr>
              </thead>
              <tbody>
                {benchmark.repositories.map((b) => (
                  <tr key={b.repository_id}>
                    <td>
                      <strong>{b.full_name}</strong>
                    </td>
                    <td>{b.maintenance_activity.commits_per_month}</td>
                    <td>{b.maintenance_activity.bug_labeled_issues_synced}</td>
                    <td>
                      {b.code_and_hotspots.latest_avg_cc ?? "—"} /{" "}
                      {b.code_and_hotspots.latest_max_cc ?? "—"}
                    </td>
                    <td>
                      {b.code_and_hotspots.top_hotspot_file ? (
                        <code>{b.code_and_hotspots.top_hotspot_file}</code>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td>{b.predictive_risk?.overall_risk_tier ?? "Not run"}</td>
                    <td>{b.cross_repo_model_perf?.pr_auc ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="alert info">
            <strong>Comparability Notes:</strong>
            <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
              {benchmark.comparability_warnings.map((w, i) => (
                <li key={i}>{w}</li>
              ))}
            </ul>
          </div>
        </div>
      )}

      <div className="grid-2">
        <div className="card">
          <h3>Cross-Repository Generalization (LOPO)</h3>
          {crossRepoEvals.length === 0 ? (
            <p className="muted">No LOPO cross-repository evaluations recorded yet.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Held-Out Repo</th>
                    <th>Algorithm</th>
                    <th>PR-AUC</th>
                    <th>MCC</th>
                    <th>Obs (Pos Rate)</th>
                  </tr>
                </thead>
                <tbody>
                  {crossRepoEvals.slice(0, 12).map((c) => (
                    <tr key={c.id}>
                      <td>{c.test_repo_name}</td>
                      <td>{c.algorithm}</td>
                      <td>{c.test_metrics.pr_auc}</td>
                      <td>{c.test_metrics.mcc}</td>
                      <td>
                        {c.observations_count} ({(c.positive_rate * 100).toFixed(1)}%)
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="card">
          <h3>Experiment Tracking Registry ({experiments.length})</h3>
          {experiments.length === 0 ? (
            <p className="muted">No ML experiment runs recorded yet.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Run</th>
                    <th>Strategy</th>
                    <th>Dataset Hash</th>
                    <th>Features</th>
                    <th>Duration</th>
                  </tr>
                </thead>
                <tbody>
                  {experiments.slice(0, 10).map((ex) => (
                    <tr key={ex.id}>
                      <td>
                        <code>{ex.run_name}</code>
                      </td>
                      <td>{ex.validation_strategy}</td>
                      <td>
                        <code>{ex.dataset_hash}</code>
                      </td>
                      <td>{ex.feature_count}</td>
                      <td>{ex.duration_seconds}s</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

