import { useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type {
  AnomalyItem,
  MLModelVersionRead,
  ModulePredictionItem,
  RepositoryListItem,
  RepositoryPredictionsResponse,
} from "../types/api";

interface Props {
  repositories: RepositoryListItem[];
  selectedRepoId: number | null;
  onSelectRepo: (id: number) => void;
  models: MLModelVersionRead[];
  predictions: RepositoryPredictionsResponse | null;
  anomalies: AnomalyItem[];
  onTrainModels: () => Promise<void>;
  onPredict: () => Promise<void>;
  onDetectAnomalies: () => Promise<void>;
  busyAction: string | null;
  error: string | null;
}

export function PredictiveRiskPanel({
  repositories,
  selectedRepoId,
  onSelectRepo,
  models,
  predictions,
  anomalies,
  onTrainModels,
  onPredict,
  onDetectAnomalies,
  busyAction,
  error,
}: Props) {
  const [selectedModule, setSelectedModule] = useState<ModulePredictionItem | null>(null);

  if (repositories.length === 0) {
    return (
      <div className="card">
        <h2>Predictive Maintenance ML & Anomaly Detection</h2>
        <p className="muted">Ingest repositories and build traceability links first.</p>
      </div>
    );
  }

  const activeModel = models.find((m) => m.is_active) ?? models[0] ?? null;
  const repoRisk = predictions?.repository_risk ?? null;
  const modules = predictions?.module_predictions ?? [];
  const activeModule =
    selectedModule && modules.find((m) => m.file_path === selectedModule.file_path)
      ? selectedModule
      : modules[0] ?? null;

  return (
    <div>
      <div className="card">
        <div className="form-row" style={{ justifyContent: "space-between" }}>
          <h2 style={{ margin: 0 }}>Predictive Maintenance Intelligence (90-Day Horizon)</h2>
          <div className="form-row">
            <select
              aria-label="Select repository for ML predictions"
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
              className="btn btn-secondary"
              disabled={busyAction !== null}
              onClick={onTrainModels}
            >
              {busyAction === "train" ? "Training..." : "Train ML Models"}
            </button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={busyAction !== null || models.length === 0}
              onClick={onPredict}
            >
              {busyAction === "predict" ? "Predicting..." : "Run Risk Prediction"}
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={busyAction !== null}
              onClick={onDetectAnomalies}
            >
              {busyAction === "anomaly" ? "Detecting..." : "Detect Anomalies"}
            </button>
          </div>
        </div>
        {error && <div className="alert err">{error}</div>}
      </div>

      {activeModel && (
        <div className="card">
          <h3>
            Active Model: <code>{activeModel.version_tag}</code> ({activeModel.algorithm})
          </h3>
          <p className="muted" style={{ fontSize: "0.84rem" }}>
            Train/Val/Test rows: {activeModel.train_rows} / {activeModel.val_rows} /{" "}
            {activeModel.test_rows} · Positive rate: {(activeModel.positive_rate * 100).toFixed(2)}%
            · Horizon: {activeModel.prediction_horizon_days} days
            {activeModel.notes ? ` · ${activeModel.notes}` : ""}
          </p>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Model / Baseline (Held-Out Temporal Test)</th>
                  <th>PR-AUC</th>
                  <th>ROC-AUC</th>
                  <th>F1</th>
                  <th>Precision</th>
                  <th>Recall</th>
                  <th>MCC</th>
                  <th>Precision@5</th>
                  <th>Brier</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(activeModel.test_metrics || {}).map(([name, m]) => (
                  <tr
                    key={name}
                    style={{
                      background:
                        name === activeModel.algorithm ? "rgba(14, 116, 144, 0.2)" : undefined,
                    }}
                  >
                    <td>
                      <strong>{name}</strong>
                    </td>
                    <td>{m.pr_auc}</td>
                    <td>{m.roc_auc ?? "—"}</td>
                    <td>{m.f1}</td>
                    <td>{m.precision}</td>
                    <td>{m.recall}</td>
                    <td>{m.mcc}</td>
                    <td>{m.precision_at_5 ?? "—"}</td>
                    <td>{m.brier_score}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {repoRisk && (
        <div className="card">
          <h3>Repository-Level Maintenance Risk Assessment</h3>
          <div className="grid-4">
            <div className="kpi">
              <div className="kpi-label">Overall Repository Risk</div>
              <div className="kpi-val">{repoRisk.overall_risk_tier}</div>
              <div className="kpi-sub">Composite index: {repoRisk.composite_score}/100</div>
            </div>
            <div className="kpi">
              <div className="kpi-label">High-Risk Modules</div>
              <div className="kpi-val">{repoRisk.high_risk_modules}</div>
              <div className="kpi-sub">Predicted prob &ge; 0.65</div>
            </div>
            <div className="kpi">
              <div className="kpi-label">Medium-Risk Modules</div>
              <div className="kpi-val">{repoRisk.medium_risk_modules}</div>
              <div className="kpi-sub">0.35 &le; prob &lt; 0.65</div>
            </div>
            <div className="kpi">
              <div className="kpi-label">Low-Risk Modules</div>
              <div className="kpi-val">{repoRisk.low_risk_modules}</div>
              <div className="kpi-sub">Predicted prob &lt; 0.35</div>
            </div>
          </div>
          <ul style={{ margin: 0, paddingLeft: 18, fontSize: "0.85rem" }}>
            {repoRisk.justification.map((j, i) => (
              <li key={i}>{j}</li>
            ))}
          </ul>
        </div>
      )}

      {modules.length > 0 && (
        <div className="grid-2">
          <div className="card">
            <h3>Module-Level Risk Predictions ({modules.length} modules)</h3>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Module Path</th>
                    <th>Risk Tier</th>
                    <th>Probability</th>
                    <th>Horizon</th>
                  </tr>
                </thead>
                <tbody>
                  {modules.slice(0, 25).map((m) => (
                    <tr
                      key={m.file_path}
                      onClick={() => setSelectedModule(m)}
                      style={{
                        cursor: "pointer",
                        background:
                          activeModule?.file_path === m.file_path
                            ? "rgba(14, 116, 144, 0.25)"
                            : undefined,
                      }}
                    >
                      <td>
                        <code>{m.file_path}</code>
                      </td>
                      <td>
                        <span
                          className={`badge ${
                            m.risk_tier === "high"
                              ? "failed"
                              : m.risk_tier === "medium"
                                ? "partial"
                                : "completed"
                          }`}
                        >
                          {m.risk_tier}
                        </span>
                      </td>
                      <td>{(m.risk_probability * 100).toFixed(1)}%</td>
                      <td>{m.horizon_days}d</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="card">
            <h3>
              Evidence & SHAP Attribution{activeModule ? `: ${activeModule.file_path}` : ""}
            </h3>
            {activeModule ? (
              <>
                <ul style={{ margin: "0 0 12px", paddingLeft: 18, fontSize: "0.85rem" }}>
                  {activeModule.evidence.map((ev, idx) => (
                    <li key={idx}>{ev}</li>
                  ))}
                </ul>
                {activeModule.shap_explanations?.top_contributors &&
                  activeModule.shap_explanations.top_contributors.length > 0 && (
                    <>
                      <h4 style={{ margin: "8px 0 6px", fontSize: "0.9rem" }}>
                        Local SHAP Drivers ({activeModule.shap_explanations.method})
                      </h4>
                      <div style={{ width: "100%", height: 190 }}>
                        <ResponsiveContainer>
                          <BarChart
                            data={activeModule.shap_explanations.top_contributors}
                            layout="vertical"
                          >
                            <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
                            <XAxis type="number" stroke="#94a3b8" fontSize={10} />
                            <YAxis
                              type="category"
                              dataKey="feature"
                              width={150}
                              stroke="#94a3b8"
                              fontSize={10}
                            />
                            <Tooltip
                              contentStyle={{
                                background: "#0f172a",
                                border: "1px solid #334155",
                              }}
                            />
                            <Bar dataKey="shap_value" name="SHAP Impact">
                              {activeModule.shap_explanations.top_contributors.map((entry, idx) => (
                                <Cell
                                  key={idx}
                                  fill={entry.shap_value >= 0 ? "#f87171" : "#34d399"}
                                />
                              ))}
                            </Bar>
                          </BarChart>
                        </ResponsiveContainer>
                      </div>
                      <p className="muted" style={{ fontSize: "0.78rem", marginTop: 6 }}>
                        {activeModule.shap_explanations.causation_disclaimer}
                      </p>
                    </>
                  )}
              </>
            ) : (
              <p className="muted">Select a module row to inspect supporting evidence.</p>
            )}
          </div>
        </div>
      )}

      <div className="card">
        <h3>Development Activity Anomalies ({anomalies.length})</h3>
        <p className="muted" style={{ fontSize: "0.84rem" }}>
          Statistical/ML anomaly detection (MAD Modified Z-Score + Isolation Forest) flags unusual
          historical activity spikes or drops separately from future bug-maintenance predictions.
        </p>
        {anomalies.length === 0 ? (
          <p className="muted">
            No anomalies detected or click <strong>Detect Anomalies</strong> to analyze monthly
            activity.
          </p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Period</th>
                  <th>Metric</th>
                  <th>Detector</th>
                  <th>Observed / Median</th>
                  <th>Severity</th>
                  <th>Description</th>
                </tr>
              </thead>
              <tbody>
                {anomalies.slice(0, 20).map((a, idx) => (
                  <tr key={`${a.period_key}-${a.metric_name}-${idx}`}>
                    <td>
                      <code>{a.period_key}</code>
                    </td>
                    <td>{a.metric_name}</td>
                    <td>{a.detector_method}</td>
                    <td>
                      {a.observed_value} / {a.baseline_median}
                    </td>
                    <td>
                      <span className={`badge ${a.severity === "high" ? "failed" : "partial"}`}>
                        {a.severity}
                      </span>
                    </td>
                    <td style={{ fontSize: "0.82rem" }}>{a.description}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

