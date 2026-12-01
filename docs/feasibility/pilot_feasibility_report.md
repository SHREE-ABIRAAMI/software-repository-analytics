# Pilot Feasibility Investigation Report

**Date:** 2026-12-01  
**Environment:** Debian 13 (`6.12.117+deb13-amd64`), Intel Core i7-8550U, 7.5 GiB RAM, Python 3.13.5, Git 2.47.3  

---

## 1. GitHub API & Rate-Limit Feasibility

- **Observed unauthenticated rate limit:** `60` requests/hour (`GET /rate_limit`).
- **Authenticated rate limit (standard GitHub REST API):** `5,000` requests/hour when `GITHUB_TOKEN` is configured.
- **Critical API Observation — `/issues` endpoint mixes Issues and Pull Requests:**
  In every tested repository, the top 100 recent closed items from `/repos/{owner}/{repo}/issues?state=closed` were **66%–88% Pull Requests**:
  - `pallets/click`: 28 actual issues, 72 PRs
  - `encode/httpx`: 13 actual issues, 87 PRs
  - `pallets/flask`: 34 actual issues, 66 PRs
  - `pytest-dev/pytest`: 12 actual issues, 88 PRs
  - **Architectural Implication:** ETL must strictly separate items containing `"pull_request"` from actual issues (`"pull_request" not in item`) and support targeted pagination / label-filtered queries.

---

## 2. Candidate Pilot Repositories Comparison

| Repository | Stars | Size (KB) | License | Bug Label(s) Observed | Closed Bug Issues (Search API) | Closed PRs Merged (per 100) | Merged PRs w/ Closing Keyword |
|---|---:|---:|---|---|---:|---:|---:|
| `pallets/click` | 17,856 | 5,573 | BSD-3-Clause | `bug` (beyond top-100 `/labels` page) | 53 | 46 | 10 |
| `encode/httpx` | 15,910 | 9,020 | BSD-3-Clause | `bug` | 98 | 33 | 0 (7 w/ `#N`) |
| `pallets/flask` | 75,358 | 12,227 | BSD-3-Clause | `bug` | 36 | 6 | 2 |
| `pytest-dev/pytest` | 14,820 | 43,963 | MIT | `type: bug`, `type: regression` | 1,317 | 34 | 16 (24 w/ `#N`) |
| `psf/requests` | — | — | — | `bug` | 122 | — | — |
| `tiangolo/fastapi` | — | — | — | Query `label:bug` returned HTTP 422 | — | — | — |

### Key Conclusions from Pilot Pool
1. **Label Diversity:** Repositories do not share a single bug label (`bug` vs `type: bug` / `type: regression` vs none in `fastapi` query). Bug-label classification must be **repository-configurable** and discovered via `/labels`.
2. **ML Training Volume:** `pallets/flask` (36 bug issues) and `pallets/click` (53) are excellent lightweight repositories for Phase 1 ETL/analytics verification, while `pytest-dev/pytest` (1,317 `type: bug` issues) provides substantial labeled history for Phase 2/3 traceability and ML feasibility. Additional Python repositories with rich bug-label volume will be evaluated in Phase 2/3.
3. **High-Noise Closed PRs:** In `pallets/flask`, 94 of 100 recent closed PRs were closed *without* merging. Unmerged PRs must never be treated as applied maintenance changes.

---

## 3. Local Git Acquisition Experiment: Treeless vs. Bare Clones

- **Experiment 1 (`git clone --filter=blob:none`):** Initialized quickly, **but** running `git log --numstat` triggered lazy per-blob network fetches over HTTPS and stalled past 60 seconds on `pallets/click`.
- **Experiment 2 (`git clone --bare`):** Downloaded a single compressed packfile and ran `git log --numstat` 100% locally:
  - `pallets/click`: bare clone **11.05s** (`6.3 MB` disk), `git log --numstat` **3.01s**, **3,416 commits**, **5,540 file-change rows** (`2,956` `.py`), `1,187` commits referencing `#N`.
  - `encode/httpx`: bare clone **3.34s** (`9.4 MB` disk), `git log --numstat` **1.49s**, **1,529 commits**, **4,684 file-change rows** (`3,426` `.py`), `1,274` commits referencing `#N`.
- **Decision:** Phase 1 will use `git clone --bare` (and `git fetch --all --prune` on incremental re-sync) for commit history and file-level churn, completely eliminating GitHub API rate-limit consumption for commits and file diffs.

---

## 4. Issue-to-File Traceability Probe (`/timeline`)

Sampled closed bug-labeled issues via `/issues/{num}/timeline`:

- **False-Positive Traps Observed:**
  - `pytest-dev/pytest#14533` had **5 `cross-referenced` PRs**, including unmerged PRs (`#14545`, `#60`) and much older historical PRs (`#332`, `#4125`).
  - `encode/httpx#2488` had a `cross-referenced` merged PR `#637` (a much older PR, chronologically incompatible with fixing `#2488`).
  - `pytest-dev/pytest#15139` was closed while its linked PR `#15135` remained open/unmerged.
- **Confirmed Linkage Signal Observed:**
  - `pytest-dev/pytest#15052` → merged PR `#15053`
  - `pytest-dev/pytest#15005` → merged PR `#15006`
  - `encode/httpx#2985` → merged PR `#2986`
  - `encode/httpx#2666` → merged PR `#2667`
- **Phase 2 Design Requirement:** Confidence classification MUST enforce:
  1. PR is **merged** (`merged_at IS NOT NULL`).
  2. Chronological plausibility (`pr.merged_at >= issue.created_at` and within reasonable proximity of `issue.closed_at`, rejecting ancient cross-referenced PRs).
  3. Explicit closing link (`Fixes/Closes/Resolves #N` or GitHub closing/connected event) for **High confidence**; bare `cross-referenced` events alone cannot earn High confidence without corroboration.

---

## 5. Historical Python AST Parsing Probe

- Tested Python 3.13 `ast.parse` on historical `.py` blobs retrieved via `git show <sha>:<path>`:
  - `pallets/click` (recent + mid-history): **30/30 parsed**, 0 failures.
  - `pallets/click` (oldest 2014 commits): **42/42 parsed**, 0 failures.
  - `encode/httpx` (recent + mid-history): **30/30 parsed**, 0 failures.
- **Observed Caveat:** Legacy regex strings trigger `SyntaxWarning: invalid escape sequence` on Python 3.13. Static-analysis modules in Phase 2 must suppress `SyntaxWarning` cleanly inside `warnings.catch_warnings()` and still perform a full comparison against `radon`, `tree-sitter`, and SonarQube before locking the Phase 2 analyzer.

