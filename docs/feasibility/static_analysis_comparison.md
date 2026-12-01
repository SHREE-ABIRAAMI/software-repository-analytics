# Static Code Analysis Tool Comparison & Selection

**Date:** 2026-12-01  
**Host Hardware:** Debian 13, Intel Core i7-8550U, 7.5 GiB RAM (~1.7 GiB free during active IDE/backend session)  
**Benchmark Dataset:** `306` historical `.py` files sampled across 6 historical snapshots (2014–2026) from `pallets/click` bare Git history.

---

## 1. Candidate Approaches Compared

| Criterion | SonarQube (Server + Scanner) | Python `ast` (Custom) | `radon` (6.0.1) | `tree-sitter` + `tree-sitter-python` | **Selected Hybrid (`radon` + Python `ast` + `tree-sitter` fallback)** |
|---|---|---|---|---|---|
| **Parse Success (306 files)** | Not executed (hardware unviable) | `306/306` (100%) | `306/306` (100%) | `306/306` (100%, 0 error trees) | `306/306` (100%) |
| **Runtime (306 files)** | High (JVM startup + DB/ES indexing) | `6.40s` (`47.8` files/s) | `27.96s` (`10.9` files/s) | `2.08s` (`147.4` files/s) | ~`28s` full metric pass (cached per `(commit_sha, file_path)`) |
| **Peak RAM Footprint** | ~2,000–4,000+ MB (JVM + Elasticsearch) | < 80 MB | < 100 MB | < 80 MB | **`133.0 MB`** (all 3 loaded together) |
| **Metric Coverage** | High (rules, duplication, cognitive CC) | Structural only (nesting, counts, imports) | Established McCabe CC, Halstead, MI, SLOC/LLOC/Comments | Syntax tree + error-tolerant spans | Full: McCabe CC + MI + SLOC + Nesting + Fn/Class size + Imports |
| **Historical Snapshot Reproducibility** | Poor (scanner expects checked-out project/workspace) | Exact (`git show <sha>:<path>`) | Exact (`git show <sha>:<path>`) | Exact (`git show <sha>:<path>`) | Exact & deterministic per commit SHA |
| **Legacy Python 2 / Syntax Error Tolerance** | Good | Fails on Python 2 `print`/syntax | Fails on Python 2 `SyntaxError` | Error-tolerant partial AST | Uses `tree-sitter` fallback if `ast`/`radon` hit `SyntaxError` |
| **Multi-Language Extensibility** | High | Python only | Python only | High (grammars per language) | Ready for non-Python grammars via `tree-sitter` |

---

## 2. Justification of Final Selection

1. **Why SonarQube was rejected:** With ~1.7–2.6 GiB available RAM on the 7.5 GiB laptop and no Docker/JVM daemon budget, running SonarQube + Elasticsearch alongside FastAPI, Vite, and ML training would cause severe memory pressure and swap thrashing, and replaying hundreds of historical Git commit snapshots through SonarQube scanners is slow and heavyweight.
2. **Why a Hybrid (`radon` + Python `ast` + `tree-sitter` fallback) was selected:**
   - **Standardized maintainability & complexity (`radon`):** Avoids inventing unvalidated complexity formulas by using established McCabe Cyclomatic Complexity (`cc_visit`), Maintainability Index (`mi_visit`), and physical/logical line counts (`raw.analyze`).
   - **Structural depth (`Python ast`):** Extracts metrics `radon` does not directly report: **max nesting depth**, **function count**, **class count**, **max/avg function LoC**, **max class LoC**, and **import dependency count**.
   - **Resilience & future multi-language readiness (`tree-sitter`):** At `2.08s` for 306 files, `tree-sitter` provides a fast structural fallback whenever older historical commits contain Python 2 syntax or minor syntax errors that raise `SyntaxError` in Python 3.13 `ast`/`radon`.
   - **Snapshot Caching:** Because `radon` takes ~`0.09s`/file, results are keyed and cached by `(repository_id, commit_sha, file_path)` in `static_metrics` so identical blobs/snapshots are never recomputed.

