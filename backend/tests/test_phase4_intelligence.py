"""Tests for Phase 4 SHAP explainability, cross-repo LOPO eval, temporal eval, drift, and benchmarking."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.main import app
from app.models.entities import (
    ChangedFile,
    Commit,
    Contributor,
    Issue,
    IssuePRLink,
    PullRequest,
    Repository,
)
from tests.test_phase3_ml_and_anomalies import _seed_synthetic_repo, _temp_settings


def _seed_second_repo(db) -> Repository:
    """Create a second distinct repository with different scale and bug pattern for LOPO."""
    t_start = datetime(2024, 3, 1, tzinfo=UTC)
    repo = Repository(
        owner="org2",
        name="web-lib",
        full_name="org2/web-lib",
        url="https://github.com/org2/web-lib",
    )
    db.add(repo)
    db.flush()

    dev = Contributor(
        repository_id=repo.id,
        identity_key="git:dev_a",
        git_name="Dev A",
        git_email_hash="hash_a",
    )
    db.add(dev)
    db.flush()

    files = ["app/router.py", "app/auth.py", "app/views.py", "app/schema.py", "app/health.py"]
    seq = 5000
    for m in range(16):
        dt = t_start + timedelta(days=m * 30)
        for idx, fpath in enumerate(files):
            hot = fpath in ("app/router.py", "app/auth.py")
            if not hot and (m + idx) % 2 == 0:
                continue
            seq += 1
            c = Commit(
                repository_id=repo.id,
                sha=f"{seq:040x}",
                author_id=dev.id,
                authored_at=dt,
                committed_at=dt,
                message=f"Modify {fpath}",
                files_changed_count=1,
                insertions=30 if hot else 6,
                deletions=12 if hot else 3,
            )
            db.add(c)
            db.flush()
            db.add(
                ChangedFile(
                    repository_id=repo.id,
                    commit_id=c.id,
                    file_path=fpath,
                    change_type="M",
                    additions=30 if hot else 6,
                    deletions=12 if hot else 3,
                )
            )
        if m >= 2:
            for f_idx, hot_file in enumerate(["app/router.py", "app/auth.py"]):
                inum = m * 10 + f_idx + 100
                iss = Issue(
                    repository_id=repo.id,
                    github_issue_id=50000 + inum,
                    number=inum,
                    title=f"Defect in {hot_file}",
                    state="closed",
                    labels=["type: bug"],
                    created_at=dt,
                    closed_at=dt + timedelta(days=2),
                    updated_at=dt + timedelta(days=2),
                )
                db.add(iss)
                db.flush()
                pr = PullRequest(
                    repository_id=repo.id,
                    github_pr_id=60000 + inum,
                    number=2000 + inum,
                    title=f"Fixes #{inum}",
                    body=f"Fixes #{inum}",
                    state="closed",
                    is_merged=True,
                    labels=["type: bug"],
                    created_at=dt + timedelta(days=1),
                    merged_at=dt + timedelta(days=2),
                    closed_at=dt + timedelta(days=2),
                    updated_at=dt + timedelta(days=2),
                )
                db.add(pr)
                db.flush()
                db.add(
                    IssuePRLink(
                        repository_id=repo.id,
                        issue_id=iss.id,
                        pr_id=pr.id,
                        is_bug_issue=True,
                        confidence="high",
                        evidence=["bug_labeled_issue", "closing_keyword_in_pr"],
                        modified_files=[hot_file],
                    )
                )
    db.commit()
    return repo


def test_phase4_shap_lopo_temporal_drift_and_benchmark(tmp_path: Path, monkeypatch) -> None:
    db_file = tmp_path / "phase4_e2e.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with TestingSession() as s:
        r1 = _seed_synthetic_repo(s, months=20, include_high_bugs=True)
        r2 = _seed_second_repo(s)
        r1_id, r2_id = r1.id, r2.id

    def override_get_db():
        s = TestingSession()
        try:
            yield s
        finally:
            s.close()

    monkeypatch.setattr("app.core.config.get_settings", lambda: _temp_settings(tmp_path))
    monkeypatch.setattr("app.ml.trainer.get_settings", lambda: _temp_settings(tmp_path))
    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as client:
            # 1. Train active model across both repos & verify HistGradientBoosting + ExperimentRun
            tr = client.post(
                "/api/v1/ml/train",
                json={"repository_ids": [r1_id, r2_id], "horizon_days": 90, "min_positives": 8},
            )
            assert tr.status_code == 200, tr.text
            assert "hist_gradient_boosting" in tr.json()["test_comparison"]
            assert len(tr.json()["global_shap_importance"]) > 0

            # 2. Predict repo 1 & verify SHAP local attributions + causation disclaimer + bug refs
            pred = client.post(f"/api/v1/repositories/{r1_id}/predict")
            assert pred.status_code == 200
            top_mod = pred.json()["module_predictions"][0]
            shap_info = top_mod["shap_explanations"]
            assert len(shap_info["top_contributors"]) > 0
            assert "do NOT automatically establish" in shap_info["causation_disclaimer"]
            assert shap_info["top_contributors"][0]["direction"] in (
                "increases_risk",
                "decreases_risk",
            )

            # 3. Temporal outcome evaluation (pending latest prediction + completed backtest)
            te = client.post(f"/api/v1/repositories/{r1_id}/temporal-eval")
            assert te.status_code == 200
            counts = te.json()["status_counts"]
            assert counts["pending_incomplete_window"] == 8  # latest predictions at obs_end!
            assert (counts["evaluated_positive"] + counts["evaluated_negative"]) > 0
            assert te.json()["aggregate_metrics"] is not None

            # 4. Cross-repository LOPO generalization evaluation
            lopo = client.post(
                "/api/v1/ml/cross-repo-eval",
                json={"repository_ids": [r1_id, r2_id]},
            )
            assert lopo.status_code == 200
            folds = lopo.json()["folds"]
            assert len(folds) == 2
            assert all(f["status"] == "evaluated" for f in folds)

            # 5. Drift monitoring (PSI + KS)
            dr = client.post(f"/api/v1/repositories/{r1_id}/monitoring/drift")
            assert dr.status_code == 200
            assert dr.json()["overall_status"] in ("healthy", "warning", "drift_detected")
            assert "changes_180d" in dr.json()["feature_drift"]

            # 6. Multi-repo benchmarking & experiments registry
            bm = client.get("/api/v1/analytics/benchmark")
            assert bm.status_code == 200
            assert len(bm.json()["repositories"]) == 2
            assert len(bm.json()["comparability_warnings"]) >= 2

            exps = client.get("/api/v1/ml/experiments")
            assert exps.status_code == 200
            assert len(exps.json()) == 2  # 1 chronological train + 1 LOPO eval
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
