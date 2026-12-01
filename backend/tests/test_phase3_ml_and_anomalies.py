"""Tests for Phase 3 leakage-free features, ML training/eval, predictions, and anomalies."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import Base, get_db
from app.main import app
from app.ml.dataset_builder import (
    build_labeled_dataset,
    compute_features_at_date,
    load_repo_history_bundle,
)
from app.ml.trainer import InsufficientTrainingDataError, train_predictive_models
from app.models.entities import (
    ChangedFile,
    Commit,
    Contributor,
    FileSnapshotMetric,
    Issue,
    IssuePRLink,
    PullRequest,
    Repository,
)


def _seed_synthetic_repo(db: Session, months: int = 18, include_high_bugs: bool = True) -> Repository:
    t_start = datetime(2024, 1, 1, tzinfo=UTC)
    repo = Repository(
        owner="org",
        name="ml-pilot",
        full_name="org/ml-pilot",
        url="https://github.com/org/ml-pilot",
    )
    db.add(repo)
    db.flush()

    authors = []
    for i in range(3):
        a = Contributor(
            repository_id=repo.id,
            identity_key=f"git:author{i}",
            git_name=f"Dev {i}",
            git_email_hash=f"hash{i}",
        )
        db.add(a)
        authors.append(a)
    db.flush()

    files = [
        "src/core.py",
        "src/parser.py",
        "src/utils.py",
        "src/config.py",
        "src/cli.py",
        "src/io.py",
        "src/format.py",
        "src/errors.py",
    ]

    seq = 0
    for m in range(months):
        base_dt = t_start + timedelta(days=m * 30)
        # Spike commits on month 12 for anomaly detector test
        repeats = 5 if m == 12 else 1
        for r in range(repeats):
            for idx, fpath in enumerate(files):
                is_risky = fpath in ("src/core.py", "src/parser.py")
                if not is_risky and (m + idx) % 2 == 1 and r == 0:
                    continue
                seq += 1
                dt = base_dt + timedelta(days=r * 2 + (idx % 3))
                c = Commit(
                    repository_id=repo.id,
                    sha=f"{seq:040x}",
                    author_id=authors[idx % len(authors)].id,
                    authored_at=dt,
                    committed_at=dt,
                    message=f"Update {fpath}",
                    files_changed_count=1,
                    insertions=40 if is_risky else 8,
                    deletions=15 if is_risky else 2,
                )
                db.add(c)
                db.flush()
                db.add(
                    ChangedFile(
                        repository_id=repo.id,
                        commit_id=c.id,
                        file_path=fpath,
                        change_type="M",
                        additions=40 if is_risky else 8,
                        deletions=15 if is_risky else 2,
                    )
                )

        # Add static snapshots every 3 months
        if m % 3 == 0:
            for fpath in files:
                is_risky = fpath in ("src/core.py", "src/parser.py")
                db.add(
                    FileSnapshotMetric(
                        repository_id=repo.id,
                        commit_sha=f"{seq:040x}",
                        snapshot_at=base_dt,
                        file_path=fpath,
                        sloc=600 if is_risky else 120,
                        cyclomatic_complexity_max=22.0 if is_risky else 4.0,
                        cyclomatic_complexity_avg=5.5 if is_risky else 1.8,
                        maintainability_index=45.0 if is_risky else 78.0,
                        max_nesting_depth=5 if is_risky else 2,
                        import_count=15 if is_risky else 3,
                    )
                )

        # Add traced bug-fix PRs for risky files across months 2..months-2
        if include_high_bugs and m >= 2:
            for f_idx, risky_file in enumerate(["src/core.py", "src/parser.py"]):
                iss_num = m * 10 + f_idx + 1
                iss = Issue(
                    repository_id=repo.id,
                    github_issue_id=10000 + iss_num,
                    number=iss_num,
                    title=f"Bug in {risky_file} m{m}",
                    state="closed",
                    labels=["bug"],
                    created_at=base_dt,
                    closed_at=base_dt + timedelta(days=3),
                    updated_at=base_dt + timedelta(days=3),
                )
                db.add(iss)
                db.flush()
                pr = PullRequest(
                    repository_id=repo.id,
                    github_pr_id=20000 + iss_num,
                    number=1000 + iss_num,
                    title=f"Fixes #{iss_num}",
                    body=f"Fixes #{iss_num}",
                    state="closed",
                    is_merged=True,
                    labels=["bug"],
                    created_at=base_dt + timedelta(days=1),
                    merged_at=base_dt + timedelta(days=3),
                    closed_at=base_dt + timedelta(days=3),
                    updated_at=base_dt + timedelta(days=3),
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
                        evidence=["bug_labeled_issue", "closing_keyword_in_pr", "pr_merged"],
                        modified_files=[risky_file],
                    )
                )
    db.commit()
    return repo


def test_features_strictly_exclude_future_data(db_session: Session) -> None:
    repo = _seed_synthetic_repo(db_session, months=10, include_high_bugs=True)
    as_of = datetime(2024, 6, 15, tzinfo=UTC)
    bundle_before = load_repo_history_bundle(db_session, repo)
    feats_before = {
        r["file_path"]: r
        for r in compute_features_at_date(bundle_before, as_of_date=as_of)
    }

    # Insert future commit, future bug PR, and future static snapshot AFTER as_of
    future_dt = as_of + timedelta(days=15)
    fc = Commit(
        repository_id=repo.id,
        sha="f" * 40,
        authored_at=future_dt,
        committed_at=future_dt,
        message="Future change",
        files_changed_count=1,
        insertions=999,
        deletions=100,
    )
    db_session.add(fc)
    db_session.flush()
    db_session.add(
        ChangedFile(
            repository_id=repo.id,
            commit_id=fc.id,
            file_path="src/utils.py",
            change_type="M",
            additions=999,
            deletions=100,
        )
    )
    db_session.add(
        FileSnapshotMetric(
            repository_id=repo.id,
            commit_sha=fc.sha,
            snapshot_at=future_dt,
            file_path="src/utils.py",
            sloc=9999,
            cyclomatic_complexity_max=99.0,
        )
    )
    db_session.commit()

    bundle_after = load_repo_history_bundle(db_session, repo)
    feats_after = {
        r["file_path"]: r
        for r in compute_features_at_date(bundle_after, as_of_date=as_of)
    }
    assert feats_before["src/utils.py"] == feats_after["src/utils.py"]


def test_dataset_excludes_incomplete_windows_and_uncertain_labels(db_session: Session) -> None:
    repo = _seed_synthetic_repo(db_session, months=12, include_high_bugs=True)
    # Add an ambiguous medium-confidence bug link touching src/config.py
    t_mid = datetime(2024, 7, 10, tzinfo=UTC)
    iss = Issue(
        repository_id=repo.id,
        github_issue_id=99001,
        number=9901,
        title="Uncertain bug",
        state="closed",
        labels=["bug"],
        created_at=t_mid - timedelta(days=2),
        closed_at=t_mid,
        updated_at=t_mid,
    )
    db_session.add(iss)
    db_session.flush()
    pr = PullRequest(
        repository_id=repo.id,
        github_pr_id=99002,
        number=9902,
        title="Mention #9901",
        state="closed",
        is_merged=True,
        labels=[],
        created_at=t_mid - timedelta(days=1),
        merged_at=t_mid,
        closed_at=t_mid,
        updated_at=t_mid,
    )
    db_session.add(pr)
    db_session.flush()
    db_session.add(
        IssuePRLink(
            repository_id=repo.id,
            issue_id=iss.id,
            pr_id=pr.id,
            is_bug_issue=True,
            confidence="medium",
            evidence=["issue_hash_reference_in_pr"],
            modified_files=["src/config.py"],
        )
    )
    db_session.commit()

    ds = build_labeled_dataset(db_session, [repo], horizon_days=90, step_days=30)
    assert ds.incomplete_windows_excluded >= 2
    assert ds.ambiguous_samples_excluded >= 1
    assert ds.positive_observations >= 10


def test_trainer_refuses_insufficient_labels(db_session: Session) -> None:
    repo = _seed_synthetic_repo(db_session, months=8, include_high_bugs=False)
    with pytest.raises(InsufficientTrainingDataError) as exc_info:
        train_predictive_models(db_session, [repo])
    assert exc_info.value.diagnostics["positive_observations"] == 0
    assert exc_info.value.diagnostics["failed_condition"] == "insufficient_confirmed_positives"


def test_phase3_ml_pipeline_and_anomalies_end_to_end(
    tmp_path: Path, monkeypatch
) -> None:
    db_file = tmp_path / "phase3_e2e.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with TestingSession() as s:
        repo = _seed_synthetic_repo(s, months=20, include_high_bugs=True)
        repo_id = repo.id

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
            train_resp = client.post(
                "/api/v1/ml/train",
                json={"repository_ids": [repo_id], "horizon_days": 90, "min_positives": 8},
            )
            assert train_resp.status_code == 200, train_resp.text
            tdata = train_resp.json()
            assert tdata["selected_algorithm"] in (
                "logistic_regression",
                "random_forest",
                "xgboost",
            )
            assert "baseline_majority" in tdata["test_comparison"]
            assert "baseline_historical_bug_freq" in tdata["test_comparison"]

            models_resp = client.get("/api/v1/ml/models")
            assert models_resp.status_code == 200
            assert len(models_resp.json()) == 1

            anom_resp = client.post(f"/api/v1/repositories/{repo_id}/anomalies/detect")
            assert anom_resp.status_code == 200
            assert len(anom_resp.json()["anomalies"]) >= 1

            pred_resp = client.post(f"/api/v1/repositories/{repo_id}/predict")
            assert pred_resp.status_code == 200
            pdata = pred_resp.json()
            assert pdata["repository_risk"]["overall_risk_tier"] in ("High", "Medium", "Low")
            assert len(pdata["module_predictions"]) == 8
            # Risky modules with bug-fix & complexity history should rank near top
            top_paths = [m["file_path"] for m in pdata["module_predictions"][:3]]
            assert any(p in top_paths for p in ("src/core.py", "src/parser.py"))

            stored_preds = client.get(f"/api/v1/repositories/{repo_id}/predictions")
            assert stored_preds.status_code == 200
            assert len(stored_preds.json()["module_predictions"]) == 8
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _temp_settings(tmp_path: Path):
    from app.core.config import Settings

    s = Settings(data_dir=tmp_path / "data", repos_cache_dir=tmp_path / "data" / "repos")
    s.ensure_directories()
    return s
