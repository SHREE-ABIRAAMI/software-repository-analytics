# API Reference, Environment Variables & Deployment Guide

## 1. Environment Configuration (`.env`)

Copy `.env.example` to `.env` before running locally or via Docker Compose:

| Variable | Default | Purpose |
|---|---|---|
| `APP_ENV` | `development` | Runtime environment (`development` / `production`) |
| `API_HOST` / `API_PORT` | `127.0.0.1` / `8000` | Uvicorn bind address and port |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Allowed frontend origins |
| `DATABASE_URL` | `sqlite:///./data/repo_analytics.db` | SQLAlchemy DSN (`sqlite:///...` or `postgresql+psycopg://...`) |
| `GITHUB_TOKEN` | *(empty)* | Optional read-only GitHub PAT (`public_repo` / read-only) raising quota from 60 to 5,000 req/hr |
| `GITHUB_API_TIMEOUT_SECONDS` | `20` | HTTPX timeout per GitHub request |
| `GITHUB_MAX_PAGES_PER_SYNC` | `10` | Max pages (100 items/page) per endpoint in authenticated mode (capped at 3 when unauthenticated) |
| `API_ACCESS_KEY` | *(empty)* | Optional shared secret; when set, all `POST`/`PUT`/`PATCH`/`DELETE` requests require `X-API-Key` |
| `DATA_DIR` / `REPOS_CACHE_DIR` | `./data` / `./data/repos` | Local storage for SQLite DB, bare Git mirrors, and `.joblib` ML artifacts |
| `VITE_API_BASE_URL` | `http://127.0.0.1:8000/api/v1` | Frontend API base URL (`/api/v1` inside Docker Nginx proxy) |

---

## 2. REST API Endpoints (`/api/v1`)

### Phase 1 — Ingestion, Data Quality & Repository Health
- `GET /api/v1/health` — Backend status, DB connectivity check, GitHub rate-limit quota.
- `POST /api/v1/repositories/validate` — Validate public GitHub URL & preview repo metadata.
- `POST /api/v1/repositories/ingest` — Queue incremental GitHub + bare Git ETL job (`202 Accepted`).
- `GET /api/v1/repositories` — List tracked repositories with entity counts & latest sync status.
- `GET /api/v1/repositories/{repo_id}` — Detailed repository summary.
- `GET /api/v1/repositories/{repo_id}/jobs` — Ingestion job history.
- `GET /api/v1/jobs/{job_id}` — Poll single ingestion job status & stage.
- `GET /api/v1/repositories/{repo_id}/quality` — ETL `DataQualityReport` history.
- `GET /api/v1/repositories/{repo_id}/analytics` — Commit, churn, issue, PR, release & contributor health analytics.
- `GET /api/v1/analytics/compare?repo_ids=1,2` — Scale-normalized & raw multi-repository comparison.

### Phase 2 — Static Analysis, Traceability & Hotspots
- `POST /api/v1/repositories/{repo_id}/static-analysis/run` — Extract historical snapshot code metrics (`Radon + AST + Tree-sitter`).
- `GET /api/v1/repositories/{repo_id}/static-analysis` — Historical complexity trends & latest file metrics.
- `POST /api/v1/repositories/{repo_id}/traceability/build` — Build/refresh confidence-scored `Issue -> PR -> Commit -> File` links.
- `GET /api/v1/repositories/{repo_id}/traceability` — Traceability report, confidence distribution, and unmapped bug issues.
- `PATCH /api/v1/traceability/links/{link_id}/audit` — Manual audit verdict (`confirmed` / `rejected` / `unreviewed`).
- `GET /api/v1/repositories/{repo_id}/hotspots` — Evidence-backed heuristic maintenance hotspot rankings.

### Phase 3 — Predictive ML & Anomaly Detection
- `POST /api/v1/ml/train` — Train & temporally evaluate classifiers vs baselines (enforces feasibility gate -> `422` if positives insufficient).
- `GET /api/v1/ml/models` — List versioned trained models and validation/test metrics.
- `POST /api/v1/repositories/{repo_id}/predict` — Generate module predictions + SHAP attributions + composite repository risk assessment.
- `GET /api/v1/repositories/{repo_id}/predictions` — Retrieve latest module predictions & assessment history.
- `POST /api/v1/repositories/{repo_id}/anomalies/detect` — Run MAD Modified Z-Score + Isolation Forest anomaly detection.
- `GET /api/v1/repositories/{repo_id}/anomalies` — List detected development anomalies.

### Phase 4 — Explainability, Cross-Repo Eval, Temporal Eval & Drift
- `POST /api/v1/ml/cross-repo-eval` & `GET /api/v1/ml/cross-repo-eval` — Leave-One-Repository-Out (LOPO) generalization evaluation.
- `GET /api/v1/ml/experiments` — SQL-backed ML experiment tracking registry.
- `GET /api/v1/analytics/benchmark` — Multi-repository maintenance & complexity benchmarking.
- `POST /api/v1/repositories/{repo_id}/temporal-eval` & `GET /api/v1/repositories/{repo_id}/temporal-eval` — Post-window evaluation against actual future outcomes.
- `POST /api/v1/repositories/{repo_id}/monitoring/drift` & `GET /api/v1/repositories/{repo_id}/monitoring/drift` — PSI + KS feature drift, prediction shift, and DQ/performance alerts.

---

## 3. Docker Compose Deployment (PostgreSQL + FastAPI + Nginx)

```bash
cp .env.example .env
# Edit .env with strong POSTGRES_PASSWORD, optional GITHUB_TOKEN, and optional API_ACCESS_KEY
docker compose up --build -d
```

Open `http://127.0.0.1:5173`. Container memory limits in `docker-compose.yml` total `2,176 MiB` (`512m` PostgreSQL + `1536m` backend + `128m` Nginx frontend) to stay responsive on an 8 GB laptop.

