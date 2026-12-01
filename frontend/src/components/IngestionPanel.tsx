import { useState } from "react";
import type {
  IngestionJobRead,
  RepositoryListItem,
  RepositoryValidateResponse,
} from "../types/api";

interface Props {
  repositories: RepositoryListItem[];
  activeJob: IngestionJobRead | null;
  onValidate: (url: string) => Promise<RepositoryValidateResponse>;
  onIngest: (url: string) => Promise<void>;
  onSelectRepo: (repoId: number, tab: "analytics" | "quality") => void;
}

export function IngestionPanel({
  repositories,
  activeJob,
  onValidate,
  onIngest,
  onSelectRepo,
}: Props) {
  const [url, setUrl] = useState("https://github.com/pallets/click");
  const [preview, setPreview] = useState<RepositoryValidateResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleValidate(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const res = await onValidate(url);
      setPreview(res);
    } catch (err) {
      setPreview(null);
      setError(err instanceof Error ? err.message : "Validation failed");
    } finally {
      setBusy(false);
    }
  }

  async function handleIngest() {
    setError(null);
    setBusy(true);
    try {
      await onIngest(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Ingestion request failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <div className="card">
        <h2>Add or Sync Public GitHub Repository</h2>
        <form onSubmit={handleValidate} className="form-row">
          <input
            type="url"
            aria-label="GitHub Repository URL"
            placeholder="https://github.com/owner/repository"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            required
          />
          <button type="submit" className="btn btn-secondary" disabled={busy}>
            Validate URL
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy}
            onClick={handleIngest}
          >
            Ingest Repository
          </button>
        </form>

        {error && <div className="alert err">{error}</div>}

        {activeJob && (
          <div className="alert info">
            <strong>Ingestion Job #{activeJob.id}:</strong>{" "}
            <span className={`badge ${activeJob.status}`}>{activeJob.status}</span>{" "}
            — Stage: <code>{activeJob.stage}</code>
            {activeJob.error_message ? ` (${activeJob.error_message})` : ""}
          </div>
        )}

        {preview && (
          <div className="alert info" style={{ marginTop: 14 }}>
            <strong>Validated:</strong> {preview.full_name} ({preview.primary_language || "Unknown"}) —{" "}
            {preview.stars_count.toLocaleString()} stars, {preview.forks_count.toLocaleString()} forks,
            license: {preview.license_spdx || "N/A"}, size: {(preview.size_kb / 1024).toFixed(1)} MB.
            {preview.description && (
              <div className="muted" style={{ marginTop: 4 }}>
                {preview.description}
              </div>
            )}
          </div>
        )}
      </div>

      <div className="card">
        <h3>Tracked Repositories ({repositories.length})</h3>
        {repositories.length === 0 ? (
          <p className="muted">
            No repositories ingested yet. Validate a public GitHub repository URL above and click{" "}
            <strong>Ingest Repository</strong>.
          </p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Repository</th>
                  <th>Language</th>
                  <th>Commits</th>
                  <th>Issues</th>
                  <th>Pull Requests</th>
                  <th>Releases</th>
                  <th>Contributors</th>
                  <th>Sync Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {repositories.map((repo) => (
                  <tr key={repo.id}>
                    <td>
                      <strong>{repo.full_name}</strong>
                      <div className="muted" style={{ fontSize: "0.78rem" }}>
                        {repo.stars_count.toLocaleString()} stars · {repo.license_spdx || "No license"}
                      </div>
                    </td>
                    <td>{repo.primary_language || "—"}</td>
                    <td>{repo.commits_count.toLocaleString()}</td>
                    <td>{repo.issues_count.toLocaleString()}</td>
                    <td>{repo.pull_requests_count.toLocaleString()}</td>
                    <td>{repo.releases_count.toLocaleString()}</td>
                    <td>{repo.contributors_count.toLocaleString()}</td>
                    <td>
                      <span className={`badge ${repo.latest_job_status || ""}`}>
                        {repo.latest_job_status || "unknown"}
                      </span>
                    </td>
                    <td>
                      <div className="form-row">
                        <button
                          type="button"
                          className="btn btn-secondary"
                          onClick={() => onSelectRepo(repo.id, "analytics")}
                        >
                          Analytics
                        </button>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          onClick={() => onSelectRepo(repo.id, "quality")}
                        >
                          Data Quality
                        </button>
                      </div>
                    </td>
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

