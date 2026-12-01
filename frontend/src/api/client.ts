import type {
  AnomalyItem,
  BenchmarkResponse,
  ComparisonResponse,
  CrossRepoEvalRecord,
  DataQualityReportRead,
  DriftReportRead,
  ExperimentRunRead,
  HealthResponse,
  HotspotsResponse,
  IngestionJobRead,
  IngestResponse,
  MLModelVersionRead,
  RepositoryAnalyticsResponse,
  RepositoryListItem,
  RepositoryPredictionsResponse,
  RepositoryValidateResponse,
  StaticAnalysisResponse,
  TemporalEvalResponse,
  TraceabilityReportResponse,
} from "../types/api";

const API_BASE =
  import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000/api/v1";

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!resp.ok) {
    let message = `Request failed (${resp.status})`;
    try {
      const errBody = await resp.json();
      if (errBody?.detail) {
        if (typeof errBody.detail === "string") {
          message = errBody.detail;
        } else if (errBody.detail?.message) {
          message = errBody.detail.message;
        } else {
          message = JSON.stringify(errBody.detail);
        }
      }
    } catch {
      // ignore non-json error body
    }
    throw new Error(message);
  }
  return (await resp.json()) as T;
}

export const api = {
  getHealth: () => requestJson<HealthResponse>("/health"),
  validateRepository: (url: string) =>
    requestJson<RepositoryValidateResponse>("/repositories/validate", {
      method: "POST",
      body: JSON.stringify({ url }),
    }),
  ingestRepository: (url: string) =>
    requestJson<IngestResponse>("/repositories/ingest", {
      method: "POST",
      body: JSON.stringify({ url }),
    }),
  listRepositories: () => requestJson<RepositoryListItem[]>("/repositories"),
  getJob: (jobId: number) => requestJson<IngestionJobRead>(`/jobs/${jobId}`),
  listRepoJobs: (repoId: number) =>
    requestJson<IngestionJobRead[]>(`/repositories/${repoId}/jobs`),
  listQualityReports: (repoId: number) =>
    requestJson<DataQualityReportRead[]>(`/repositories/${repoId}/quality`),
  getAnalytics: (repoId: number) =>
    requestJson<RepositoryAnalyticsResponse>(`/repositories/${repoId}/analytics`),
  compareRepositories: (repoIds: number[]) =>
    requestJson<ComparisonResponse>(`/analytics/compare?repo_ids=${repoIds.join(",")}`),
  runStaticAnalysis: (repoId: number, maxSnapshots = 5) =>
    requestJson<{ snapshots_processed: number; files_analyzed: number; files_cached: number }>(
      `/repositories/${repoId}/static-analysis/run`,
      { method: "POST", body: JSON.stringify({ max_snapshots: maxSnapshots }) }
    ),
  getStaticAnalysis: (repoId: number) =>
    requestJson<StaticAnalysisResponse>(`/repositories/${repoId}/static-analysis`),
  getHotspots: (repoId: number) =>
    requestJson<HotspotsResponse>(`/repositories/${repoId}/hotspots`),
  buildTraceability: (repoId: number) =>
    requestJson<TraceabilityReportResponse>(`/repositories/${repoId}/traceability/build`, {
      method: "POST",
    }),
  getTraceability: (repoId: number) =>
    requestJson<TraceabilityReportResponse>(`/repositories/${repoId}/traceability`),
  auditTraceabilityLink: (
    linkId: number,
    audit_status: "unreviewed" | "confirmed" | "rejected",
    audit_notes?: string
  ) =>
    requestJson<{ id: number; audit_status: string; audit_notes: string | null }>(
      `/traceability/links/${linkId}/audit`,
      { method: "PATCH", body: JSON.stringify({ audit_status, audit_notes }) }
    ),
  trainModels: (repositoryIds?: number[]) =>
    requestJson<Record<string, unknown>>("/ml/train", {
      method: "POST",
      body: JSON.stringify({ repository_ids: repositoryIds ?? null }),
    }),
  listModels: () => requestJson<MLModelVersionRead[]>("/ml/models"),
  predictRepository: (repoId: number, modelVersionId?: number) =>
    requestJson<RepositoryPredictionsResponse>(`/repositories/${repoId}/predict`, {
      method: "POST",
      body: JSON.stringify({ model_version_id: modelVersionId ?? null }),
    }),
  getPredictions: (repoId: number) =>
    requestJson<RepositoryPredictionsResponse>(`/repositories/${repoId}/predictions`),
  detectAnomalies: (repoId: number) =>
    requestJson<{ anomalies: AnomalyItem[]; note: string }>(
      `/repositories/${repoId}/anomalies/detect`,
      { method: "POST" }
    ),
  listAnomalies: (repoId: number) =>
    requestJson<{ anomalies: AnomalyItem[] }>(`/repositories/${repoId}/anomalies`),
  runCrossRepoEval: () =>
    requestJson<Record<string, unknown>>("/ml/cross-repo-eval", { method: "POST" }),
  listCrossRepoEvals: () => requestJson<CrossRepoEvalRecord[]>("/ml/cross-repo-eval"),
  listExperiments: () => requestJson<ExperimentRunRead[]>("/ml/experiments"),
  getBenchmark: () => requestJson<BenchmarkResponse>("/analytics/benchmark"),
  runTemporalEval: (repoId: number) =>
    requestJson<TemporalEvalResponse>(`/repositories/${repoId}/temporal-eval`, {
      method: "POST",
    }),
  getTemporalEval: (repoId: number) =>
    requestJson<TemporalEvalResponse>(`/repositories/${repoId}/temporal-eval`),
  runDriftCheck: (repoId: number) =>
    requestJson<DriftReportRead>(`/repositories/${repoId}/monitoring/drift`, {
      method: "POST",
    }),
  listDriftReports: (repoId: number) =>
    requestJson<DriftReportRead[]>(`/repositories/${repoId}/monitoring/drift`),
};

