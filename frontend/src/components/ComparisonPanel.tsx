import { useEffect, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "../api/client";
import type { ComparisonResponse, RepositoryListItem } from "../types/api";

interface Props {
  repositories: RepositoryListItem[];
}

export function ComparisonPanel({ repositories }: Props) {
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [comparison, setComparison] = useState<ComparisonResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (selectedIds.length === 0 && repositories.length >= 2) {
      setSelectedIds(repositories.slice(0, 2).map((r) => r.id));
    }
  }, [repositories, selectedIds.length]);

  useEffect(() => {
    if (selectedIds.length < 2) {
      setComparison(null);
      return;
    }
    setLoading(true);
    setError(null);
    api
      .compareRepositories(selectedIds)
      .then(setComparison)
      .catch((err) => setError(err instanceof Error ? err.message : "Comparison failed"))
      .finally(() => setLoading(false));
  }, [selectedIds]);

  function toggleRepo(id: number) {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  }

  if (repositories.length < 2) {
    return (
      <div className="card">
        <h2>Multi-Repository Comparison</h2>
        <p className="muted">
          Ingest at least 2 repositories to run scale-normalized multi-repository comparisons.
        </p>
      </div>
    );
  }

  const chartData =
    comparison?.repositories.map((r) => ({
      name: r.full_name,
      commits_per_month: r.normalized_metrics.commits_per_month,
      commits_per_author: r.normalized_metrics.commits_per_active_author,
      releases_per_year: r.normalized_metrics.releases_per_year,
    })) ?? [];

  return (
    <div>
      <div className="card">
        <h2>Multi-Repository Scale-Normalized Comparison</h2>
        <div className="form-row">
          {repositories.map((repo) => (
            <label key={repo.id} className="pill" style={{ cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={selectedIds.includes(repo.id)}
                onChange={() => toggleRepo(repo.id)}
              />
              {repo.full_name}
            </label>
          ))}
        </div>
        {error && <div className="alert err">{error}</div>}
        {loading && <p className="muted">Computing normalized comparison...</p>}
      </div>

      {comparison && (
        <>
          <div className="card">
            <h3>Scale-Normalized Indicators</h3>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Repository</th>
                    <th>Commits / Month</th>
                    <th>Commits / Author</th>
                    <th>Churn / Commit</th>
                    <th>Issue Closure %</th>
                    <th>Median Issue Hours</th>
                    <th>PR Merge %</th>
                    <th>Median PR Hours</th>
                    <th>Releases / Year</th>
                    <th>Top-3 Share %</th>
                    <th>Gini</th>
                  </tr>
                </thead>
                <tbody>
                  {comparison.repositories.map((r) => (
                    <tr key={r.repository_id}>
                      <td>
                        <strong>{r.full_name}</strong>
                      </td>
                      <td>{r.normalized_metrics.commits_per_month}</td>
                      <td>{r.normalized_metrics.commits_per_active_author}</td>
                      <td>{r.normalized_metrics.churn_per_commit}</td>
                      <td>{r.normalized_metrics.issue_closure_rate_pct ?? "N/A"}</td>
                      <td>{r.normalized_metrics.median_issue_resolution_hours ?? "N/A"}</td>
                      <td>{r.normalized_metrics.pr_merge_rate_pct ?? "N/A"}</td>
                      <td>{r.normalized_metrics.median_pr_merge_hours ?? "N/A"}</td>
                      <td>{r.normalized_metrics.releases_per_year}</td>
                      <td>{r.normalized_metrics.top_3_contributor_share_pct}%</td>
                      <td>{r.normalized_metrics.commit_gini}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="alert info">
              <strong>Methodology Notes:</strong>
              <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
                {comparison.normalization_notes.map((n, i) => (
                  <li key={i}>{n}</li>
                ))}
              </ul>
            </div>
          </div>

          <div className="grid-2">
            <div className="card">
              <h3>Normalized Velocity Comparison</h3>
              <div style={{ width: "100%", height: 270 }}>
                <ResponsiveContainer>
                  <BarChart data={chartData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
                    <XAxis dataKey="name" stroke="#94a3b8" fontSize={11} />
                    <YAxis stroke="#94a3b8" fontSize={11} />
                    <Tooltip
                      contentStyle={{ background: "#0f172a", border: "1px solid #334155" }}
                    />
                    <Legend />
                    <Bar dataKey="commits_per_month" name="Commits / Month" fill="#38bdf8" />
                    <Bar dataKey="commits_per_author" name="Commits / Author" fill="#34d399" />
                    <Bar dataKey="releases_per_year" name="Releases / Year" fill="#a78bfa" />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="card">
              <h3>Raw Scale Context</h3>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Repository</th>
                      <th>Active Months</th>
                      <th>Commits</th>
                      <th>Total Churn</th>
                      <th>Authors</th>
                      <th>Issues</th>
                      <th>PRs</th>
                    </tr>
                  </thead>
                  <tbody>
                    {comparison.repositories.map((r) => (
                      <tr key={r.repository_id}>
                        <td>{r.full_name}</td>
                        <td>{r.raw_metrics.active_months}</td>
                        <td>{r.raw_metrics.total_commits.toLocaleString()}</td>
                        <td>{r.raw_metrics.total_churn.toLocaleString()}</td>
                        <td>{r.raw_metrics.active_commit_authors}</td>
                        <td>{r.raw_metrics.total_issues}</td>
                        <td>{r.raw_metrics.total_pull_requests}</td>
                      </tr>
                    ))}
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

