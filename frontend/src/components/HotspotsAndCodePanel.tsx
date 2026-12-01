import { useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type {
  HotspotItem,
  HotspotsResponse,
  RepositoryListItem,
  StaticAnalysisResponse,
} from "../types/api";

interface Props {
  repositories: RepositoryListItem[];
  selectedRepoId: number | null;
  onSelectRepo: (id: number) => void;
  staticAnalysis: StaticAnalysisResponse | null;
  hotspots: HotspotsResponse | null;
  onRunStaticAnalysis: () => Promise<void>;
  running: boolean;
  error: string | null;
}

export function HotspotsAndCodePanel({
  repositories,
  selectedRepoId,
  onSelectRepo,
  staticAnalysis,
  hotspots,
  onRunStaticAnalysis,
  running,
  error,
}: Props) {
  const [selectedHotspot, setSelectedHotspot] = useState<HotspotItem | null>(null);

  if (repositories.length === 0) {
    return (
      <div className="card">
        <h2>Static Code Analysis & Maintenance Hotspots</h2>
        <p className="muted">Ingest a repository first to run snapshot code analysis.</p>
      </div>
    );
  }

  const trendData =
    staticAnalysis?.snapshot_trends.map((t) => ({
      date: t.snapshot_at ? t.snapshot_at.slice(0, 10) : t.commit_sha.slice(0, 7),
      avg_cc: t.avg_cc,
      max_cc: t.max_cc,
      avg_mi: t.avg_maintainability_index,
      sloc: t.total_sloc,
    })) ?? [];

  const activeHotspot =
    selectedHotspot &&
    hotspots?.hotspots.find((h) => h.file_path === selectedHotspot.file_path)
      ? selectedHotspot
      : hotspots?.hotspots[0] ?? null;

  return (
    <div>
      <div className="card">
        <div className="form-row" style={{ justifyContent: "space-between" }}>
          <h2 style={{ margin: 0 }}>Static Code Analysis & Maintenance Hotspots</h2>
          <div className="form-row">
            <select
              aria-label="Select repository for static analysis"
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
              disabled={running}
              onClick={onRunStaticAnalysis}
            >
              {running ? "Analyzing Snapshots..." : "Run Historical Static Analysis"}
            </button>
          </div>
        </div>
        {error && <div className="alert err">{error}</div>}
        {hotspots && (
          <div className="alert warn" style={{ marginTop: 12 }}>
            <strong>Heuristic Historical Indicator:</strong> {hotspots.disclaimer}
          </div>
        )}
      </div>

      {trendData.length > 0 && (
        <div className="grid-2">
          <div className="card">
            <h3>Historical Code Complexity Across Commit Snapshots</h3>
            <div style={{ width: "100%", height: 260 }}>
              <ResponsiveContainer>
                <LineChart data={trendData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
                  <XAxis dataKey="date" stroke="#94a3b8" fontSize={11} />
                  <YAxis stroke="#94a3b8" fontSize={11} />
                  <Tooltip
                    contentStyle={{ background: "#0f172a", border: "1px solid #334155" }}
                  />
                  <Legend />
                  <Line type="monotone" dataKey="avg_cc" name="Avg CC" stroke="#38bdf8" />
                  <Line type="monotone" dataKey="max_cc" name="Max CC" stroke="#f87171" />
                  <Line
                    type="monotone"
                    dataKey="avg_mi"
                    name="Avg Maintainability Index"
                    stroke="#34d399"
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="card">
            <h3>
              Selected Hotspot Evidence{activeHotspot ? `: ${activeHotspot.file_path}` : ""}
            </h3>
            {activeHotspot ? (
              <>
                <ul style={{ margin: "0 0 12px", paddingLeft: 18, fontSize: "0.86rem" }}>
                  {activeHotspot.evidence.map((ev, idx) => (
                    <li key={idx}>{ev}</li>
                  ))}
                </ul>
                {activeHotspot.monthly_history.length > 0 && (
                  <div style={{ width: "100%", height: 170 }}>
                    <ResponsiveContainer>
                      <BarChart data={activeHotspot.monthly_history}>
                        <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
                        <XAxis dataKey="month" stroke="#94a3b8" fontSize={10} />
                        <YAxis stroke="#94a3b8" fontSize={10} />
                        <Tooltip
                          contentStyle={{ background: "#0f172a", border: "1px solid #334155" }}
                        />
                        <Bar dataKey="changes" name="Commits" fill="#38bdf8" />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                )}
              </>
            ) : (
              <p className="muted">No hotspot data available yet.</p>
            )}
          </div>
        </div>
      )}

      {hotspots && hotspots.hotspots.length > 0 && (
        <div className="card">
          <h3>
            Maintenance Hotspot Rankings (Showing {hotspots.hotspots.length} of{" "}
            {hotspots.total_files_evaluated ?? hotspots.hotspots.length} Python files)
          </h3>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>File Path</th>
                  <th>Heuristic Index</th>
                  <th>Changes (90d)</th>
                  <th>Total Churn</th>
                  <th>Traced Bugs (Hi/Med)</th>
                  <th>Max CC</th>
                  <th>MI</th>
                  <th>Top Author Share</th>
                </tr>
              </thead>
              <tbody>
                {hotspots.hotspots.slice(0, 25).map((h) => (
                  <tr
                    key={h.file_path}
                    onClick={() => setSelectedHotspot(h)}
                    style={{
                      cursor: "pointer",
                      background:
                        activeHotspot?.file_path === h.file_path
                          ? "rgba(14, 116, 144, 0.25)"
                          : undefined,
                    }}
                  >
                    <td>
                      <code>{h.file_path}</code>
                    </td>
                    <td>
                      <strong>{h.heuristic_hotspot_score}</strong>
                    </td>
                    <td>
                      {h.change_count} ({h.recent_changes_90d})
                    </td>
                    <td>{h.total_churn.toLocaleString()}</td>
                    <td>
                      {h.high_confidence_bug_fixes} / {h.medium_confidence_bug_fixes}
                    </td>
                    <td>{h.static_metrics?.cyclomatic_complexity_max ?? "—"}</td>
                    <td>{h.static_metrics?.maintainability_index ?? "—"}</td>
                    <td>
                      {h.top_contributor_share_pct}% ({h.contributor_count} authors)
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {staticAnalysis && staticAnalysis.latest_files.length > 0 && (
        <div className="card">
          <h3>Latest Snapshot Source Metrics ({staticAnalysis.latest_files.length} files)</h3>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>File</th>
                  <th>Tool</th>
                  <th>SLOC</th>
                  <th>Functions</th>
                  <th>Classes</th>
                  <th>Max Nesting</th>
                  <th>CC Avg / Max</th>
                  <th>MI</th>
                  <th>Imports</th>
                </tr>
              </thead>
              <tbody>
                {staticAnalysis.latest_files.slice(0, 25).map((f) => (
                  <tr key={f.file_path}>
                    <td>
                      <code>{f.file_path}</code>
                    </td>
                    <td>{f.analysis_tool}</td>
                    <td>{f.sloc}</td>
                    <td>{f.function_count}</td>
                    <td>{f.class_count}</td>
                    <td>{f.max_nesting_depth}</td>
                    <td>
                      {f.cyclomatic_complexity_avg} / {f.cyclomatic_complexity_max}
                    </td>
                    <td>{f.maintainability_index ?? "—"}</td>
                    <td>{f.import_count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}

