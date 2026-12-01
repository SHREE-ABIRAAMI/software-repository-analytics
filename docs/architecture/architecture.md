# Software Repository Analytics & Predictive Maintenance Intelligence Platform — Architecture

## 1. Design Principles & Hardware Constraints

- **Target Host:** Debian 13, Intel Core i7-8550U, 7.5 GiB RAM (no GPU, limited free RAM).
- **Resource Consciousness:**
  - No heavyweight JVM/broker daemons (no Airflow, Celery, Elasticsearch, or SonarQube server required in Phase 1).
  - Bare Git clones (`git clone --bare`) stored under `data/repos/` for fast, low-memory streaming of commit logs and file diffs.
  - SQLite in WAL mode as zero-daemon default (`DATABASE_URL`), with full SQLAlchemy 2.x + Alembic portability to PostgreSQL (`postgresql+psycopg://`) in Phase 5 / Docker Compose.

---

## 2. Layered Component Architecture

```text
React + TypeScript + Vite Frontend (Port 5173)
  │  HTTP JSON (/api/v1/*)
  ▼
FastAPI Backend (Port 8000)
  ├── API Layer (app/api/)          : Request validation, structured errors, OpenAPI
  ├── Ingestion Layer (app/ingestion/):
  │     ├── GitHubClient            : Async HTTPX client (PAT optional, ETag, rate-limit guard, retries)
  │     └── GitRepoClient           : Local bare clone/fetch + streaming `git log --numstat`
  ├── ETL Pipeline (app/etl/)       : Extract -> Validate -> Clean -> Transform -> Integrate -> DQ Report -> Load
  ├── Analytics Layer (app/analytics/): Repo health metrics + scale-normalized multi-repo comparison
  └── [Phase 2–4 Extensions]        : Static Analysis, Traceability Engine, Hotspot Engine, ML/SHAP, Anomaly
  │  SQLAlchemy 2.x + Alembic
  ▼
Relational Database (SQLite WAL / PostgreSQL)
```

---

## 3. Database Schema (Phase 1 Core + Extension Readiness)

1. **`repositories`**: `id`, `owner`, `name`, `full_name` (unique), `url`, `description`, `default_branch`, `primary_language`, `license_spdx`, `stars_count`, `forks_count`, `open_issues_count`, `github_created_at`, `github_pushed_at`, `last_synced_at`, `etag_state` (JSON), `created_at`, `updated_at`.
2. **`contributors`**: `id`, `repository_id` (FK), `identity_key` (unique per repo: `gh:<id>` or `git:<email_hash>`), `github_user_id`, `login`, `git_name`, `git_email_hash`, `avatar_url`, `created_at`.
3. **`commits`**: `id`, `repository_id` (FK), `sha` (unique per repo), `author_id` (FK → `contributors`), `authored_at` (UTC, indexed), `committed_at` (UTC), `message`, `files_changed_count`, `insertions`, `deletions`, `is_merge`.
4. **`changed_files`**: `id`, `repository_id` (FK), `commit_id` (FK → `commits`), `file_path` (indexed), `previous_path`, `change_type` (`A`/`M`/`D`/`R`), `additions`, `deletions`, `is_binary`.
5. **`issues`**: `id`, `repository_id` (FK), `github_issue_id`, `number` (unique per repo), `title`, `body`, `state` (`open`/`closed`), `labels` (JSON), `author_id` (FK), `created_at` (UTC, indexed), `closed_at` (UTC), `updated_at` (UTC). *(Strictly excludes GitHub PRs.)*
6. **`pull_requests`**: `id`, `repository_id` (FK), `github_pr_id`, `number` (unique per repo), `title`, `body`, `state` (`open`/`closed`), `is_merged`, `labels` (JSON), `author_id` (FK), `created_at` (UTC, indexed), `merged_at` (UTC), `closed_at` (UTC), `updated_at` (UTC), `merge_commit_sha`, `additions`, `deletions`, `changed_files_count`.
7. **`pull_request_commits`**: `pr_id` (FK → `pull_requests`), `commit_sha`, `commit_id` (nullable FK → `commits`), composite PK `(pr_id, commit_sha)`.
8. **`releases`**: `id`, `repository_id` (FK), `github_release_id`, `tag_name` (unique per repo), `name`, `published_at` (UTC), `created_at` (UTC), `is_prerelease`, `is_draft`.
9. **`ingestion_jobs`**: `id`, `repository_id` (FK), `status` (`queued`/`running`/`completed`/`failed`/`partial`), `stage`, `started_at`, `finished_at`, `cursor_state` (JSON), `records_processed` (JSON), `error_message`.
10. **`data_quality_reports`**: `id`, `ingestion_job_id` (FK), `repository_id` (FK), `checked_at`, `total_records`, `commits_checked`, `issues_checked`, `prs_checked`, `missing_timestamps`, `missing_authors`, `duplicates_skipped`, `orphaned_references`, `prs_filtered_from_issues`, `warnings` (JSON), `summary` (JSON).

---

## 4. Phase 1 ETL Pipeline Stages

1. **Extract:** Validate GitHub URL (`https://github.com/{owner}/{repo}`), fetch repository metadata, labels, releases, issues, and PRs (plus PR commits when within rate-limit budget) via GitHub REST API with `ETag` caching; clone/fetch bare Git repository locally and stream `git log --numstat` commits & changed files.
2. **Validate:** Enforce schema types, verify non-empty SHAs/numbers, check required UTC timestamps, filter out PRs returned by GitHub's `/issues` endpoint, detect orphaned PR→commit links.
3. **Clean & Normalize:** Normalize all timestamps to timezone-aware/naive UTC consistently, canonicalize file paths (handle Git rename syntax `old => new` / `{old => new}`), hash raw contributor emails (privacy-aware `git_email_hash`) while preserving contributor identity resolution.
4. **Transform & Integrate:** Deduplicate commits by `(repository_id, sha)`, issues/PRs by `(repository_id, number)`, releases by `(repository_id, tag_name)`; reconcile PR `merge_commit_sha` and `pull_request_commits` against local `commits` table.
5. **Data Quality Audit:** Compute `DataQualityReport` metrics (record counts, missing values vs zero values, duplicates skipped, orphaned PR-commit SHAs, API truncation warnings if `GITHUB_MAX_PAGES_PER_SYNC` capped pagination).
6. **Load:** Transactional batch upserts via SQLAlchemy, updating `repositories.last_synced_at` and `ingestion_jobs.status`.

---

## 5. Phase 1 API Surface (`/api/v1`)

- `GET /api/v1/health` — Backend & DB connectivity check + GitHub rate-limit status.
- `POST /api/v1/repositories/validate` — Validate public GitHub URL and preview repository metadata without full ingestion.
- `POST /api/v1/repositories/ingest` — Register repository and start incremental ingestion job (returns `job_id`).
- `GET /api/v1/repositories` — List tracked repositories with summary counts & latest sync status.
- `GET /api/v1/repositories/{repo_id}` — Repository metadata and latest data quality summary.
- `GET /api/v1/repositories/{repo_id}/jobs` — Ingestion job history, progress stage, and error details.
- `GET /api/v1/repositories/{repo_id}/quality` — Full Data Quality reports for the repository.
- `GET /api/v1/repositories/{repo_id}/analytics` — Health analytics (commit trends, issue creation/closure & resolution stats, PR activity/merge time/backlog, releases, contributor distribution & Gini/top-share concentration).
- `GET /api/v1/analytics/compare?repo_ids=1,2` — Multi-repository comparison returning both raw totals and scale-normalized rates (per month, per active contributor, per 100 commits, merge/closure ratios).

