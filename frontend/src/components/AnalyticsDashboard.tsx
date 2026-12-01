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
import type { RepositoryAnalyticsResponse, RepositoryListItem } from "../types/api";

interface Props {
  repositories: RepositoryListItem[];
  selectedRepoId: number | null;
  onSelectRepo: (id: number) => void;
  analytics: RepositoryAnalyticsResponse | null;
  loading: boolean;
  error: string | null;
}

export function AnalyticsDashboard({
  repositories,
  selectedRepoId,
  onSelectRepo,
  analytics,
  loading,
  error,
}: Props) {
  if (repositories.length === 0) {
    return (
      <div className="card">
        <h2>Repository Health Analytics</h2>
        <p className="muted">Ingest a repository first to compute repository health analytics.</p>
      </div>
    );
  }

  const ov = analytics?.overview;
  const iss = analytics?.issue_analytics;
  const pr = analytics?.pull_request_analytics;
  const rel = analytics?.release_analytics;
  const contrib = analytics?.contributor_analytics;
  const recentMonths = analytics ? analytics.monthly_trends.slice(-24) : [];

  return (
    <div>
      <div className="card">
        <div className="form-row" style={{ justifyContent: "space-between" }}>
          <h2 style={{ margin: 0 }}>Repository Health Analytics</h2>
          <select
            aria-label="Select repository for analytics"
            value={selectedRepoId ?? ""}
            onChange={(e) => onSelectRepo(Number(e.target.value))}
          >
            {repositories.map((r) => (
              <option key={r.id} value={r.id}>
                {r.full_name}
              </option>
            ))}
          </select>
        </div>
        {error && <div className="alert err">{error}</div>}
        {loading && <p className="muted">Loading computed repository analytics...</p>}
      </div>

      {analytics && ov && iss && pr && rel && contrib && (
        <>
          <div className="grid-4">
            <div className="kpi">
              <div className="kpi-label">Total Commits</div>
              <div className="kpi-val">{ov.total_commits.toLocaleString()}</div>
              <div className="kpi-sub">
                90d: {ov.recent_commits_90d} vs prior {ov.prior_commits_90d}
                {ov.commit_trend_90d_pct !== null ? ` (${ov.commit_trend_90d_pct}%)` : ""}
              </div>
            </div>
            <div className="kpi">
              <div className="kpi-label">Code Churn (Lines)</div>
              <div className="kpi-val">{ov.total_churn.toLocaleString()}</div>
              <div className="kpi-sub">
                +{ov.total_insertions.toLocaleString()} / -{ov.total_deletions.toLocaleString()}
              </div>
            </div>
            <div className="kpi">
              <div className="kpi-label">Issues (Open / Closed)</div>
              <div className="kpi-val">
                {iss.open_issues} / {iss.closed_issues}
              </div>
              <div className="kpi-sub">
                Bug-labeled: {iss.bug_labeled_issues} · Median resolve:{" "}
                {iss.median_resolution_hours !== null ? `${iss.median_resolution_hours}h` : "N/A"}
              </div>
            </div>
            <div className="kpi">
              <div className="kpi-label">Pull Requests</div>
              <div className="kpi-val">
                {pr.merged_prs} merged · {pr.open_backlog} open
              </div>
              <div className="kpi-sub">
                Merge rate: {pr.merge_rate_pct !== null ? `${pr.merge_rate_pct}%` : "N/A"} · Median:{" "}
                {pr.median_merge_hours !== null ? `${pr.median_merge_hours}h` : "N/A"}
              </div>
            </div>
          </div>

          <div className="grid-2">
            <div className="card">
              <h3>Monthly Commit Activity (Last 24 Active Months)</h3>
              <div style={{ width: "100%", height: 280 }}>
                <ResponsiveContainer>
                  <LineChart data={recentMonths}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
                    <XAxis dataKey="month" stroke="#94a3b8" fontSize={11} />
                    <YAxis stroke="#94a3b8" fontSize={11} />
                    <Tooltip
                      contentStyle={{ background: "#0f172a", border: "1px solid #334155" }}
                    />
                    <Legend />
                    <Line
                      type="monotone"
                      dataKey="commits"
                      name="Commits"
                      stroke="#38bdf8"
                      strokeWidth={2}
                      dot={false}
                    />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="card">
              <h3>Monthly Issues & Pull Requests</h3>
              <div style={{ width: "100%", height: 280 }}>
                <ResponsiveContainer>
                  <BarChart data={recentMonths}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
                    <XAxis dataKey="month" stroke="#94a3b8" fontSize={11} />
                    <YAxis stroke="#94a3b8" fontSize={11} />
                    <Tooltip
                      contentStyle={{ background: "#0f172a", border: "1px solid #334155" }}
                    />
                    <Legend />
                    <Bar dataKey="issues_opened" name="Issues Opened" fill="#f59e0b" />
                    <Bar dataKey="bug_issues_opened" name="Bug Issues" fill="#ef4444" />
                    <Bar dataKey="prs_merged" name="PRs Merged" fill="#10b981" />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>

          <div className="grid-2">
            <div className="card">
              <h3>
                Contributor Concentration (Authors: {contrib.active_commit_authors} · Gini:{" "}
                {contrib.gini_coefficient})
              </h3>
              <p className="muted" style={{ fontSize: "0.84rem" }}>
                Top 1 contributor share: <strong>{contrib.top_1_share_pct}%</strong> · Top 3
                share: <strong>{contrib.top_3_share_pct}%</strong>
              </p>
              <div style={{ width: "100%", height: 260 }}>
                <ResponsiveContainer>
                  <BarChart data={contrib.top_contributors.slice(0, 8)} layout="vertical">
                    <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
                    <XAxis type="number" stroke="#94a3b8" fontSize={11} />
                    <YAxis
                      type="category"
                      dataKey="name"
                      width={130}
                      stroke="#94a3b8"
                      fontSize={11}
                    />
                    <Tooltip
                      contentStyle={{ background: "#0f172a", border: "1px solid #334155" }}
                    />
                    <Bar dataKey="commits" name="Commits" fill="#38bdf8" />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="card">
              <h3>
                Releases ({rel.total_releases} synced · {rel.releases_per_year}/yr)
              </h3>
              <p className="muted" style={{ fontSize: "0.84rem" }}>
                Median interval between releases:{" "}
                <strong>
                  {rel.median_days_between_releases !== null
                    ? `${rel.median_days_between_releases} days`
                    : "N/A"}
                </strong>
              </p>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Tag</th>
                      <th>Name</th>
                      <th>Published</th>
                      <th>Type</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rel.recent_releases.length === 0 ? (
                      <tr>
                        <td colSpan={4} className="muted">
                          No published releases recorded.
                        </td>
                      </tr>
                    ) : (
                      rel.recent_releases.map((r) => (
                        <tr key={r.tag_name}>
                          <td>
                            <code>{r.tag_name}</code>
                          </td>
                          <td>{r.name}</td>
                          <td>{r.published_at ? r.published_at.slice(0, 10) : "—"}</td>
                          <td>{r.is_prerelease ? "Pre-release" : "Stable"}</td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}

