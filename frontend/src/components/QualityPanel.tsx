import type {
  DataQualityReportRead,
  IngestionJobRead,
  RepositoryListItem,
} from "../types/api";

interface Props {
  repositories: RepositoryListItem[];
  selectedRepoId: number | null;
  onSelectRepo: (id: number) => void;
  reports: DataQualityReportRead[];
  jobs: IngestionJobRead[];
}

export function QualityPanel({
  repositories,
  selectedRepoId,
  onSelectRepo,
  reports,
  jobs,
}: Props) {
  if (repositories.length === 0) {
    return (
      <div className="card">
        <h2>Data Quality & ETL Execution Logs</h2>
        <p className="muted">Ingest a repository first to inspect ETL data quality reports.</p>
      </div>
    );
  }

  return (
    <div>
      <div className="card">
        <div className="form-row" style={{ justifyContent: "space-between" }}>
          <h2 style={{ margin: 0 }}>Data Quality & ETL Pipeline Reports</h2>
          <select
            aria-label="Select repository for quality report"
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
      </div>

      {reports.length === 0 ? (
        <div className="card">
          <p className="muted">No completed Data Quality reports for this repository yet.</p>
        </div>
      ) : (
        reports.map((rep) => (
          <div className="card" key={rep.id}>
            <h3>
              Report #{rep.id} (Job #{rep.ingestion_job_id}) — Completeness:{" "}
              {rep.summary.completeness_pct ?? 100}%
            </h3>
            <div className="grid-4">
              <div className="kpi">
                <div className="kpi-label">Records Checked</div>
                <div className="kpi-val">{rep.total_records.toLocaleString()}</div>
                <div className="kpi-sub">
                  Commits: {rep.commits_checked} · Issues: {rep.issues_checked} · PRs:{" "}
                  {rep.prs_checked}
                </div>
              </div>
              <div className="kpi">
                <div className="kpi-label">PRs Filtered from /issues</div>
                <div className="kpi-val">{rep.prs_filtered_from_issues}</div>
                <div className="kpi-sub">Separated strictly from issue counts</div>
              </div>
              <div className="kpi">
                <div className="kpi-label">Missing Fields</div>
                <div className="kpi-val">
                  {rep.missing_timestamps + rep.missing_authors}
                </div>
                <div className="kpi-sub">
                  Timestamps: {rep.missing_timestamps} · Authors: {rep.missing_authors}
                </div>
              </div>
              <div className="kpi">
                <div className="kpi-label">Orphaned / Duplicates</div>
                <div className="kpi-val">
                  {rep.orphaned_references} / {rep.duplicates_skipped}
                </div>
                <div className="kpi-sub">Orphaned PR SHAs / Skipped duplicates</div>
              </div>
            </div>
            {rep.warnings.length > 0 && (
              <div className="alert warn">
                <strong>Pipeline Warnings:</strong>
                <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
                  {rep.warnings.map((w, idx) => (
                    <li key={idx}>{w}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        ))
      )}

      <div className="card">
        <h3>Ingestion Job History</h3>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Job ID</th>
                <th>Status</th>
                <th>Stage</th>
                <th>Records Loaded</th>
                <th>Started</th>
                <th>Finished</th>
                <th>Error</th>
              </tr>
            </thead>
            <tbody>
              {jobs.map((job) => (
                <tr key={job.id}>
                  <td>#{job.id}</td>
                  <td>
                    <span className={`badge ${job.status}`}>{job.status}</span>
                  </td>
                  <td>
                    <code>{job.stage}</code>
                  </td>
                  <td>
                    {Object.entries(job.records_processed || {})
                      .map(([k, v]) => `${k}: ${v}`)
                      .join(", ") || "—"}
                  </td>
                  <td>{job.started_at.slice(0, 19).replace("T", " ")}</td>
                  <td>{job.finished_at ? job.finished_at.slice(0, 19).replace("T", " ") : "—"}</td>
                  <td className="muted">{job.error_message || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

