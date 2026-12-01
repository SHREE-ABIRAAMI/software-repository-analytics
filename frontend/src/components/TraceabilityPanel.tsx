import { useState } from "react";
import type { RepositoryListItem, TraceabilityReportResponse } from "../types/api";

interface Props {
  repositories: RepositoryListItem[];
  selectedRepoId: number | null;
  onSelectRepo: (id: number) => void;
  report: TraceabilityReportResponse | null;
  onBuildTraceability: () => Promise<void>;
  onAuditLink: (
    linkId: number,
    status: "unreviewed" | "confirmed" | "rejected"
  ) => Promise<void>;
  building: boolean;
  error: string | null;
}

export function TraceabilityPanel({
  repositories,
  selectedRepoId,
  onSelectRepo,
  report,
  onBuildTraceability,
  onAuditLink,
  building,
  error,
}: Props) {
  const [confFilter, setConfFilter] = useState<string>("all");

  if (repositories.length === 0) {
    return (
      <div className="card">
        <h2>Issue-to-File Traceability</h2>
        <p className="muted">Ingest a repository first to build evidence-based traceability links.</p>
      </div>
    );
  }

  const summary = report?.summary;
  const filteredLinks = (report?.links ?? []).filter(
    (lnk) => confFilter === "all" || lnk.confidence === confFilter
  );

  return (
    <div>
      <div className="card">
        <div className="form-row" style={{ justifyContent: "space-between" }}>
          <h2 style={{ margin: 0 }}>Evidence-Based Issue → PR → Commit → File Traceability</h2>
          <div className="form-row">
            <select
              aria-label="Select repository for traceability"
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
              disabled={building}
              onClick={onBuildTraceability}
            >
              {building ? "Building Links..." : "Build Traceability Links"}
            </button>
          </div>
        </div>
        {error && <div className="alert err">{error}</div>}
      </div>

      {summary && (
        <div className="grid-4">
          <div className="kpi">
            <div className="kpi-label">High Confidence Links</div>
            <div className="kpi-val">{summary.confidence_distribution.high ?? 0}</div>
            <div className="kpi-sub">Eligible for ML label construction</div>
          </div>
          <div className="kpi">
            <div className="kpi-label">Medium / Low Links</div>
            <div className="kpi-val">
              {summary.confidence_distribution.medium ?? 0} /{" "}
              {summary.confidence_distribution.low ?? 0}
            </div>
            <div className="kpi-sub">Secondary / audit-only links</div>
          </div>
          <div className="kpi">
            <div className="kpi-label">Rejected Links</div>
            <div className="kpi-val">{summary.confidence_distribution.rejected ?? 0}</div>
            <div className="kpi-sub">Unmerged or pre-issue PR references</div>
          </div>
          <div className="kpi">
            <div className="kpi-label">Bug Issues (Mapped / Unmapped)</div>
            <div className="kpi-val">
              {summary.mapped_bug_issues} / {summary.unmapped_bug_issues}
            </div>
            <div className="kpi-sub">Total bug-labeled: {summary.bug_labeled_issues}</div>
          </div>
        </div>
      )}

      {report && (
        <div className="card">
          <div className="form-row" style={{ justifyContent: "space-between", marginBottom: 12 }}>
            <h3 style={{ margin: 0 }}>Mapped Issue → PR → File Chains ({filteredLinks.length})</h3>
            <select
              aria-label="Filter traceability confidence"
              value={confFilter}
              onChange={(e) => setConfFilter(e.target.value)}
            >
              <option value="all">All Confidence Levels</option>
              <option value="high">High Confidence</option>
              <option value="medium">Medium Confidence</option>
              <option value="low">Low Confidence</option>
              <option value="rejected">Rejected</option>
            </select>
          </div>

          {filteredLinks.length === 0 ? (
            <p className="muted">
              No links match this filter. Click <strong>Build Traceability Links</strong> to evaluate
              stored issues, PRs, and commits.
            </p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Issue</th>
                    <th>Pull Request</th>
                    <th>Confidence</th>
                    <th>Evidence & Reason</th>
                    <th>Modified Files</th>
                    <th>Manual Audit</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredLinks.slice(0, 40).map((lnk) => (
                    <tr key={lnk.id}>
                      <td>
                        <strong>#{lnk.issue_number}</strong> {lnk.issue_title}
                        <div className="muted" style={{ fontSize: "0.76rem" }}>
                          {lnk.is_bug_issue ? "Bug-labeled" : "Non-bug"} ·{" "}
                          {lnk.issue_labels.join(", ") || "no labels"}
                        </div>
                      </td>
                      <td>
                        <strong>PR #{lnk.pr_number}</strong> {lnk.pr_title}
                      </td>
                      <td>
                        <span
                          className={`badge ${
                            lnk.confidence === "high"
                              ? "completed"
                              : lnk.confidence === "rejected"
                                ? "failed"
                                : "partial"
                          }`}
                        >
                          {lnk.confidence}
                        </span>
                      </td>
                      <td style={{ maxWidth: 320 }}>
                        <div style={{ fontSize: "0.8rem" }}>
                          {lnk.rejection_reason || lnk.acceptance_reason}
                        </div>
                        <div className="muted" style={{ fontSize: "0.74rem" }}>
                          {lnk.evidence.join(" · ")}
                        </div>
                      </td>
                      <td>
                        {lnk.modified_files_count > 0 ? (
                          <span style={{ fontSize: "0.8rem" }}>
                            <code>{lnk.modified_files.slice(0, 3).join(", ")}</code>
                            {lnk.modified_files_count > 3
                              ? ` (+${lnk.modified_files_count - 3} more)`
                              : ""}
                          </span>
                        ) : (
                          <span className="muted">No local files linked</span>
                        )}
                      </td>
                      <td>
                        <div className="form-row">
                          <span className="badge">{lnk.audit_status}</span>
                          <button
                            type="button"
                            className="btn btn-secondary"
                            onClick={() => onAuditLink(lnk.id, "confirmed")}
                          >
                            Confirm
                          </button>
                          <button
                            type="button"
                            className="btn btn-secondary"
                            onClick={() => onAuditLink(lnk.id, "rejected")}
                          >
                            Reject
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
      )}
    </div>
  );
}

