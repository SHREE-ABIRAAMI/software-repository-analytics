import { useCallback, useEffect, useState } from "react";
import { api } from "./api/client";
import { AnalyticsDashboard } from "./components/AnalyticsDashboard";
import { ComparisonPanel } from "./components/ComparisonPanel";
import { HotspotsAndCodePanel } from "./components/HotspotsAndCodePanel";
import { IngestionPanel } from "./components/IngestionPanel";
import { IntelligenceEvalPanel } from "./components/IntelligenceEvalPanel";
import { PredictiveRiskPanel } from "./components/PredictiveRiskPanel";
import { QualityPanel } from "./components/QualityPanel";
import { TraceabilityPanel } from "./components/TraceabilityPanel";
import type {
  AnomalyItem,
  BenchmarkResponse,
  CrossRepoEvalRecord,
  DataQualityReportRead,
  DriftReportRead,
  ExperimentRunRead,
  HealthResponse,
  HotspotsResponse,
  IngestionJobRead,
  MLModelVersionRead,
  RepositoryAnalyticsResponse,
  RepositoryListItem,
  RepositoryPredictionsResponse,
  StaticAnalysisResponse,
  TemporalEvalResponse,
  TraceabilityReportResponse,
} from "./types/api";

type Tab =
  | "ingest"
  | "analytics"
  | "hotspots"
  | "traceability"
  | "predictive"
  | "intelligence"
  | "quality"
  | "compare";

export function App() {
  const [tab, setTab] = useState<Tab>("ingest");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [repositories, setRepositories] = useState<RepositoryListItem[]>([]);
  const [selectedRepoId, setSelectedRepoId] = useState<number | null>(null);
  const [activeJob, setActiveJob] = useState<IngestionJobRead | null>(null);

  const [analytics, setAnalytics] = useState<RepositoryAnalyticsResponse | null>(null);
  const [analyticsLoading, setAnalyticsLoading] = useState(false);
  const [analyticsError, setAnalyticsError] = useState<string | null>(null);

  const [qualityReports, setQualityReports] = useState<DataQualityReportRead[]>([]);
  const [repoJobs, setRepoJobs] = useState<IngestionJobRead[]>([]);

  const [staticAnalysis, setStaticAnalysis] = useState<StaticAnalysisResponse | null>(null);
  const [hotspots, setHotspots] = useState<HotspotsResponse | null>(null);
  const [phase2Busy, setPhase2Busy] = useState(false);
  const [phase2Error, setPhase2Error] = useState<string | null>(null);

  const [traceability, setTraceability] = useState<TraceabilityReportResponse | null>(null);
  const [traceBusy, setTraceBusy] = useState(false);
  const [traceError, setTraceError] = useState<string | null>(null);

  const [models, setModels] = useState<MLModelVersionRead[]>([]);
  const [predictions, setPredictions] = useState<RepositoryPredictionsResponse | null>(null);
  const [anomalies, setAnomalies] = useState<AnomalyItem[]>([]);
  const [mlBusy, setMlBusy] = useState<string | null>(null);
  const [mlError, setMlError] = useState<string | null>(null);

  const [temporalEval, setTemporalEval] = useState<TemporalEvalResponse | null>(null);
  const [driftReports, setDriftReports] = useState<DriftReportRead[]>([]);
  const [crossRepoEvals, setCrossRepoEvals] = useState<CrossRepoEvalRecord[]>([]);
  const [benchmark, setBenchmark] = useState<BenchmarkResponse | null>(null);
  const [experiments, setExperiments] = useState<ExperimentRunRead[]>([]);
  const [evalBusy, setEvalBusy] = useState<string | null>(null);
  const [evalError, setEvalError] = useState<string | null>(null);

  const refreshRepositories = useCallback(async () => {
    const list = await api.listRepositories();
    setRepositories(list);
    setSelectedRepoId((prev) => (prev !== null ? prev : list[0]?.id ?? null));
  }, []);

  useEffect(() => {
    api
      .getHealth()
      .then((h) => {
        setHealth(h);
        setHealthError(null);
      })
      .catch((err) => setHealthError(err instanceof Error ? err.message : "API offline"));
    refreshRepositories().catch(() => {});
  }, [refreshRepositories]);

  useEffect(() => {
    if (!activeJob || !["queued", "running"].includes(activeJob.status)) {
      return;
    }
    const timer = window.setInterval(async () => {
      try {
        const updated = await api.getJob(activeJob.id);
        setActiveJob(updated);
        if (!["queued", "running"].includes(updated.status)) {
          await refreshRepositories();
          setSelectedRepoId(updated.repository_id);
        }
      } catch {
        // ignore transient polling errors
      }
    }, 1500);
    return () => window.clearInterval(timer);
  }, [activeJob, refreshRepositories]);

  useEffect(() => {
    if (tab !== "analytics" || selectedRepoId === null) {
      return;
    }
    setAnalyticsLoading(true);
    setAnalyticsError(null);
    api
      .getAnalytics(selectedRepoId)
      .then(setAnalytics)
      .catch((err) => setAnalyticsError(err instanceof Error ? err.message : "Failed to load"))
      .finally(() => setAnalyticsLoading(false));
  }, [tab, selectedRepoId]);

  useEffect(() => {
    if (tab !== "quality" || selectedRepoId === null) {
      return;
    }
    Promise.all([
      api.listQualityReports(selectedRepoId),
      api.listRepoJobs(selectedRepoId),
    ])
      .then(([reps, jobs]) => {
        setQualityReports(reps);
        setRepoJobs(jobs);
      })
      .catch(() => {});
  }, [tab, selectedRepoId]);

  const loadHotspotsAndCode = useCallback(async (repoId: number) => {
    setPhase2Error(null);
    try {
      const [sa, hs] = await Promise.all([
        api.getStaticAnalysis(repoId),
        api.getHotspots(repoId),
      ]);
      setStaticAnalysis(sa);
      setHotspots(hs);
    } catch (err) {
      setPhase2Error(err instanceof Error ? err.message : "Failed to load hotspots");
    }
  }, []);

  useEffect(() => {
    if (tab === "hotspots" && selectedRepoId !== null) {
      loadHotspotsAndCode(selectedRepoId);
    }
  }, [tab, selectedRepoId, loadHotspotsAndCode]);

  const loadTraceability = useCallback(async (repoId: number) => {
    setTraceError(null);
    try {
      const rep = await api.getTraceability(repoId);
      setTraceability(rep);
    } catch (err) {
      setTraceError(err instanceof Error ? err.message : "Failed to load traceability");
    }
  }, []);

  useEffect(() => {
    if (tab === "traceability" && selectedRepoId !== null) {
      loadTraceability(selectedRepoId);
    }
  }, [tab, selectedRepoId, loadTraceability]);

  const loadPredictiveState = useCallback(async (repoId: number) => {
    setMlError(null);
    try {
      const [mList, predRes, anomRes] = await Promise.all([
        api.listModels(),
        api.getPredictions(repoId),
        api.listAnomalies(repoId),
      ]);
      setModels(mList);
      setPredictions(predRes);
      setAnomalies(anomRes.anomalies);
    } catch (err) {
      setMlError(err instanceof Error ? err.message : "Failed to load ML state");
    }
  }, []);

  useEffect(() => {
    if (tab === "predictive" && selectedRepoId !== null) {
      loadPredictiveState(selectedRepoId);
    }
  }, [tab, selectedRepoId, loadPredictiveState]);

  const loadIntelligenceState = useCallback(async (repoId: number) => {
    setEvalError(null);
    try {
      const [te, dr, cr, bm, ex] = await Promise.all([
        api.getTemporalEval(repoId),
        api.listDriftReports(repoId),
        api.listCrossRepoEvals(),
        api.getBenchmark(),
        api.listExperiments(),
      ]);
      setTemporalEval(te);
      setDriftReports(dr);
      setCrossRepoEvals(cr);
      setBenchmark(bm);
      setExperiments(ex);
    } catch (err) {
      setEvalError(err instanceof Error ? err.message : "Failed to load evaluation data");
    }
  }, []);

  useEffect(() => {
    if (tab === "intelligence" && selectedRepoId !== null) {
      loadIntelligenceState(selectedRepoId);
    }
  }, [tab, selectedRepoId, loadIntelligenceState]);

  async function handleIngest(url: string) {
    const res = await api.ingestRepository(url);
    const job = await api.getJob(res.job_id);
    setActiveJob(job);
    await refreshRepositories();
    setSelectedRepoId(res.repository_id);
  }

  async function handleRunStaticAnalysis() {
    if (selectedRepoId === null) return;
    setPhase2Busy(true);
    setPhase2Error(null);
    try {
      await api.runStaticAnalysis(selectedRepoId, 5);
      await loadHotspotsAndCode(selectedRepoId);
    } catch (err) {
      setPhase2Error(err instanceof Error ? err.message : "Static analysis failed");
    } finally {
      setPhase2Busy(false);
    }
  }

  async function handleBuildTraceability() {
    if (selectedRepoId === null) return;
    setTraceBusy(true);
    setTraceError(null);
    try {
      const rep = await api.buildTraceability(selectedRepoId);
      setTraceability(rep);
    } catch (err) {
      setTraceError(err instanceof Error ? err.message : "Traceability build failed");
    } finally {
      setTraceBusy(false);
    }
  }

  async function handleAuditLink(
    linkId: number,
    auditStatus: "unreviewed" | "confirmed" | "rejected"
  ) {
    if (selectedRepoId === null) return;
    await api.auditTraceabilityLink(linkId, auditStatus);
    await loadTraceability(selectedRepoId);
  }

  async function handleTrainModels() {
    if (selectedRepoId === null) return;
    setMlBusy("train");
    setMlError(null);
    try {
      await api.trainModels();
      await loadPredictiveState(selectedRepoId);
    } catch (err) {
      setMlError(err instanceof Error ? err.message : "Training failed");
    } finally {
      setMlBusy(null);
    }
  }

  async function handlePredictRepo() {
    if (selectedRepoId === null) return;
    setMlBusy("predict");
    setMlError(null);
    try {
      const res = await api.predictRepository(selectedRepoId);
      setPredictions(res);
    } catch (err) {
      setMlError(err instanceof Error ? err.message : "Prediction failed");
    } finally {
      setMlBusy(null);
    }
  }

  async function handleDetectAnomalies() {
    if (selectedRepoId === null) return;
    setMlBusy("anomaly");
    setMlError(null);
    try {
      const res = await api.detectAnomalies(selectedRepoId);
      setAnomalies(res.anomalies);
    } catch (err) {
      setMlError(err instanceof Error ? err.message : "Anomaly detection failed");
    } finally {
      setMlBusy(null);
    }
  }

  async function handleRunTemporalEval() {
    if (selectedRepoId === null) return;
    setEvalBusy("temporal");
    setEvalError(null);
    try {
      const res = await api.runTemporalEval(selectedRepoId);
      setTemporalEval(res);
    } catch (err) {
      setEvalError(err instanceof Error ? err.message : "Temporal evaluation failed");
    } finally {
      setEvalBusy(null);
    }
  }

  async function handleRunDriftCheck() {
    if (selectedRepoId === null) return;
    setEvalBusy("drift");
    setEvalError(null);
    try {
      await api.runDriftCheck(selectedRepoId);
      await loadIntelligenceState(selectedRepoId);
    } catch (err) {
      setEvalError(err instanceof Error ? err.message : "Drift check failed");
    } finally {
      setEvalBusy(null);
    }
  }

  async function handleRunCrossRepoEval() {
    if (selectedRepoId === null) return;
    setEvalBusy("cross");
    setEvalError(null);
    try {
      await api.runCrossRepoEval();
      await loadIntelligenceState(selectedRepoId);
    } catch (err) {
      setEvalError(err instanceof Error ? err.message : "Cross-repo evaluation failed");
    } finally {
      setEvalBusy(null);
    }
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <h1>RepoAnalytics</h1>
          <p>
            Software Repository Analytics & Predictive Maintenance Intelligence Platform · Phase 4
          </p>
        </div>
        <div className="status-pills">
          <span className={`pill ${health ? "ok" : "err"}`}>
            API: {health ? `${health.status} (${health.database})` : healthError || "connecting..."}
          </span>
          {health?.github && (
            <span className={`pill ${health.github.authenticated ? "ok" : "warn"}`}>
              GitHub:{" "}
              {health.github.authenticated ? "Authenticated" : "Unauthenticated"}{" "}
              {health.github.remaining !== undefined
                ? `(${health.github.remaining}/${health.github.limit} left)`
                : ""}
            </span>
          )}
        </div>
      </header>

      <nav className="tabs" aria-label="Primary Navigation">
        <button
          type="button"
          className={`tab-btn ${tab === "ingest" ? "active" : ""}`}
          onClick={() => setTab("ingest")}
        >
          Repositories & Ingestion
        </button>
        <button
          type="button"
          className={`tab-btn ${tab === "analytics" ? "active" : ""}`}
          onClick={() => setTab("analytics")}
        >
          Health Analytics
        </button>
        <button
          type="button"
          className={`tab-btn ${tab === "hotspots" ? "active" : ""}`}
          onClick={() => setTab("hotspots")}
        >
          Static Analysis & Hotspots
        </button>
        <button
          type="button"
          className={`tab-btn ${tab === "traceability" ? "active" : ""}`}
          onClick={() => setTab("traceability")}
        >
          Issue-to-File Traceability
        </button>
        <button
          type="button"
          className={`tab-btn ${tab === "predictive" ? "active" : ""}`}
          onClick={() => setTab("predictive")}
        >
          Predictive ML & Anomalies
        </button>
        <button
          type="button"
          className={`tab-btn ${tab === "intelligence" ? "active" : ""}`}
          onClick={() => setTab("intelligence")}
        >
          Eval, Drift & Benchmarking
        </button>
        <button
          type="button"
          className={`tab-btn ${tab === "quality" ? "active" : ""}`}
          onClick={() => setTab("quality")}
        >
          Data Quality & Jobs
        </button>
        <button
          type="button"
          className={`tab-btn ${tab === "compare" ? "active" : ""}`}
          onClick={() => setTab("compare")}
        >
          Multi-Repo Comparison
        </button>
      </nav>

      {tab === "ingest" && (
        <IngestionPanel
          repositories={repositories}
          activeJob={activeJob}
          onValidate={(url) => api.validateRepository(url)}
          onIngest={handleIngest}
          onSelectRepo={(id, nextTab) => {
            setSelectedRepoId(id);
            setTab(nextTab);
          }}
        />
      )}

      {tab === "analytics" && (
        <AnalyticsDashboard
          repositories={repositories}
          selectedRepoId={selectedRepoId}
          onSelectRepo={setSelectedRepoId}
          analytics={analytics}
          loading={analyticsLoading}
          error={analyticsError}
        />
      )}

      {tab === "hotspots" && (
        <HotspotsAndCodePanel
          repositories={repositories}
          selectedRepoId={selectedRepoId}
          onSelectRepo={setSelectedRepoId}
          staticAnalysis={staticAnalysis}
          hotspots={hotspots}
          onRunStaticAnalysis={handleRunStaticAnalysis}
          running={phase2Busy}
          error={phase2Error}
        />
      )}

      {tab === "traceability" && (
        <TraceabilityPanel
          repositories={repositories}
          selectedRepoId={selectedRepoId}
          onSelectRepo={setSelectedRepoId}
          report={traceability}
          onBuildTraceability={handleBuildTraceability}
          onAuditLink={handleAuditLink}
          building={traceBusy}
          error={traceError}
        />
      )}

      {tab === "predictive" && (
        <PredictiveRiskPanel
          repositories={repositories}
          selectedRepoId={selectedRepoId}
          onSelectRepo={setSelectedRepoId}
          models={models}
          predictions={predictions}
          anomalies={anomalies}
          onTrainModels={handleTrainModels}
          onPredict={handlePredictRepo}
          onDetectAnomalies={handleDetectAnomalies}
          busyAction={mlBusy}
          error={mlError}
        />
      )}

      {tab === "intelligence" && (
        <IntelligenceEvalPanel
          repositories={repositories}
          selectedRepoId={selectedRepoId}
          onSelectRepo={setSelectedRepoId}
          temporalEval={temporalEval}
          driftReports={driftReports}
          crossRepoEvals={crossRepoEvals}
          benchmark={benchmark}
          experiments={experiments}
          onRunTemporalEval={handleRunTemporalEval}
          onRunDriftCheck={handleRunDriftCheck}
          onRunCrossRepoEval={handleRunCrossRepoEval}
          busyAction={evalBusy}
          error={evalError}
        />
      )}

      {tab === "quality" && (
        <QualityPanel
          repositories={repositories}
          selectedRepoId={selectedRepoId}
          onSelectRepo={setSelectedRepoId}
          reports={qualityReports}
          jobs={repoJobs}
        />
      )}

      {tab === "compare" && <ComparisonPanel repositories={repositories} />}
    </div>
  );
}

export default App;
