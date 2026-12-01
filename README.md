# Software Repository Analytics & Predictive Maintenance Intelligence Platform

An end-to-end data engineering, software repository mining, static code analysis, and explainable predictive maintenance platform that transforms historical GitHub and Git activity into evidence-backed maintenance intelligence.

> **Core Principle:** Every prediction must have traceable historical evidence, every ML label must come from a verified source (`Issue -> PR -> Commit -> File`), heuristic hotspot indices are never presented as ML probabilities, and models are evaluated against strictly future observed outcomes.

---

## 1. Architecture & Project Structure

```text
RepoAnalytics/
├── .env.example                       # Environment template (never commit real .env secrets)
├── .gitignore                         # Excludes .env, data/, .venv/, node_modules/, *.db
├── docker-compose.yml                 # PostgreSQL 17 + FastAPI + Nginx production stack
├── .github/workflows/ci.yml           # Automated Ruff, Alembic, Pytest, Vitest, & Vite checks
├── PROJECT_STATUS.md                  # Phase completion log & verified test metrics
├── docs/
│   ├── feasibility/
│   │   ├── pilot_feasibility_report.md       # GitHub API, bare-Git, & traceability probe results
│   │   └── static_analysis_comparison.md     # Radon vs Python AST vs Tree-sitter vs SonarQube
│   └── architecture/
│       ├── architecture.md                   # Component layers, DB schema, & Phase 1 ETL
│       ├── ml_target_and_features.md         # 90d target definition, leakage guards, & features
│       └── api_and_deployment.md             # Full /api/v1 reference, env vars, & Docker guide
├── backend/
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── pyproject.toml
│   ├── alembic/                       # Database migrations (Phases 1–4)
│   ├── app/
│   │   ├── main.py                    # FastAPI app, security headers, API key guard, error handlers
│   │   ├── core/                      # Settings, SQLAlchemy engine/sessions, logging
│   │   ├── models/                    # 18 relational ORM tables across Phases 1–4
│   │   ├── schemas/                   # Pydantic v2 request/response validation schemas
│   │   ├── api/                       # Versioned routers (/api/v1/*) + shared dependencies
│   │   ├── ingestion/                 # URL validator, async GitHub client, bare Git client
│   │   ├── etl/                       # Extract -> Validate -> Clean -> Transform -> DQ -> Load
│   │   ├── analytics/                 # Health analytics, scale-normalized comparison, benchmarking
│   │   ├── analysis/                  # Radon + AST + Tree-sitter snapshot analyzer & cache
│   │   ├── traceability/              # Confidence-scored Issue -> PR -> Commit -> File engine
│   │   ├── hotspots/                  # Evidence-backed heuristic hotspot rankings & trends
│   │   ├── ml/                        # Dataset builder, trainer, predictor, SHAP, LOPO, drift, temporal eval
│   │   └── anomaly/                   # MAD Modified Z-Score + Isolation Forest anomaly detection
│   └── tests/                         # Pytest suite (ingestion, ETL, Phase 2–5 integration & security)
└── frontend/
    ├── Dockerfile
    ├── nginx.conf
    ├── package.json
    ├── vite.config.ts
    └── src/
        ├── api/client.ts              # Typed REST client
        ├── types/api.ts               # TypeScript API contracts
        ├── components/                # 7 interactive analytical views + Recharts charts
        └── tests/App.test.tsx         # Vitest + React Testing Library integration tests
```

---

## 2. Technical Methodology Summary

- **Data Acquisition & ETL (Phase 1):** Combines conditional/ETag-cached GitHub REST API calls with local `git clone --bare` mirrors (`git log --numstat` + `git fetch`) so full commit/file history does not consume GitHub API quota. Strictly separates Pull Requests returned inside GitHub's `/issues` endpoint, hashes contributor emails, ignores ephemeral `merge_commit_sha` values on unmerged PRs, and records per-job `DataQualityReport` audits.
- **Static Code Analysis (Phase 2):** Selected **Radon + Python AST + Tree-sitter fallback** after benchmarking 306 historical `.py` snapshots from `pallets/click` (`133.0 MB` peak RSS, `100%` parse rate). SonarQube was rejected due to ~2–4 GB JVM/Elasticsearch overhead on an 8 GB laptop. Snapshots are keyed and cached by `(repository_id, commit_sha, file_path)`.
- **Issue-to-File Traceability (Phase 2):** Links `Issue -> PR -> Commit -> Modified File` with explicit confidence tiers (`high`, `medium`, `low`, `rejected`), rejecting unmerged PRs and chronologically invalid pre-issue references, resolving 2-parent merge commit diffs via `git diff-tree -m --first-parent`, and supporting manual audit verdicts.
- **Predictive ML & Temporal Validation (Phase 3):** Predicts 90-day future bug-related maintenance (`y=1` only from High-confidence bug-labeled `Issue -> PR -> File` events in fully observed `[t_k, t_k + 90d]` windows). Uses strictly historical features `<= t_k`, chronological Train/Val/Test splits with 90-day embargo when span permits, imbalance-aware metrics (PR-AUC, ROC-AUC, MCC, Precision@K, Brier), baselines (`majority`, `historical_bug_freq`), and a feasibility gate (`422`) when confirmed positive labels are insufficient.
- **Explainability, Cross-Repo Eval & Monitoring (Phase 4):** Integrates **SHAP** (`LinearExplainer` / `TreeExplainer`) with explicit non-causation disclaimers, Leave-One-Repository-Out (LOPO) evaluation, post-window temporal outcome tracking (excluding incomplete tail windows), PSI + Kolmogorov-Smirnov (`ks_2samp`) drift monitoring, and a zero-daemon SQL-backed `ExperimentRun` registry.

---

## 3. Setup & Execution on Debian Linux

### Local Development (SQLite WAL default — zero extra daemon RAM)

```bash
cp .env.example .env
# Recommended: set a read-only GITHUB_TOKEN in .env for 5,000 req/hr quota
```

**Backend:**
```bash
cd backend
./.venv/bin/alembic upgrade head
./.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```
*(If creating `.venv` from scratch on a fresh Debian machine: `python3 -m venv .venv && ./.venv/bin/pip install -r requirements.txt`.)*

**Frontend:**
```bash
cd frontend
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```

Open `http://127.0.0.1:5173` in your browser.

### Containerized Production Stack (PostgreSQL + FastAPI + Nginx)
See [api_and_deployment.md](docs/architecture/api_and_deployment.md) (`docker compose up --build -d`).

---

## 4. Automated Testing & Quality Checks

```bash
# Backend lint, Alembic check, & full test suite
cd backend
./.venv/bin/ruff check app tests
./.venv/bin/pytest -v

# Frontend unit/integration tests, TypeScript check, & production build
cd frontend
npm test
npm run build
```

---

## 5. Demonstration Workflow

1. **Ingest & Validate (Tab 1):** Enter `https://github.com/pallets/click` → **Validate URL** → **Ingest Repository**. Watch job progress through `git_sync`, `github_issues`, `github_prs`, `github_releases` to `completed`.
2. **Data Quality & Health Analytics (Tabs 2 & 7):** Inspect `DataQualityReport` (completeness %, PRs separated from `/issues`, pipeline warnings) and **Health Analytics** (commit/churn charts, median resolution & merge hours, contributor Gini, releases).
3. **Static Analysis, Hotspots & Traceability (Tabs 3 & 4):** Click **Run Historical Static Analysis** to inspect complexity trends across historical commit snapshots and click any hotspot to inspect its evidence and monthly commit chart. Click **Build Traceability Links** to inspect confidence levels and confirm/reject links via manual audit.
4. **Predictive ML, SHAP, Drift & Benchmarking (Tabs 5, 6 & 8):** Detect development anomalies (`MAD + Isolation Forest`), run **Check Data/Model Drift** (PSI + KS), compare repositories in **Multi-Repo Comparison**, and — once bug-rich repositories (e.g., `pytest-dev/pytest`) are ingested with `GITHUB_TOKEN` — train models, inspect SHAP drivers, run temporal post-window outcome evaluation, and run LOPO cross-repository evaluation.

---

## 6. Known Limitations & Future Improvements

- **GitHub Rate Limit without Token:** Unauthenticated mode allows only 60 requests/hour and caps API pagination at 3 pages/endpoint; supervised ML training requires `GITHUB_TOKEN` to ingest full bug-issue histories on repositories like `pytest-dev/pytest`.
- **Language Support:** Phase 2–4 static snapshot metrics currently target Python `.py` files (`radon` + `ast` + `tree-sitter-python`); Tree-sitter makes adding JavaScript/TypeScript/Go/Java grammars straightforward in future work.
- **Label Granularity:** Modification by a bug-fix PR is evidence of bug-related maintenance, not proof that every modified file caused the original defect.
- **Future Improvements:** Add GraphQL `closingIssuesReferences` batching for faster traceability, additional language grammars via `tree-sitter`, and line/Hunk-level blame attribution.
