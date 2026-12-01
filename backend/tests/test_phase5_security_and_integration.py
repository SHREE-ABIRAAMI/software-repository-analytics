"""Phase 5 security headers, optional API key protection, and error-handling tests."""

from pathlib import Path

from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.core.database import Base, get_db
from app.main import app


def test_security_headers_and_api_access_key(tmp_path: Path, monkeypatch) -> None:
    db_file = tmp_path / "phase5_sec.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        s = TestingSession()
        try:
            yield s
        finally:
            s.close()

    sec_settings = Settings(
        data_dir=tmp_path / "data",
        repos_cache_dir=tmp_path / "data" / "repos",
        api_access_key=SecretStr("super-secret-test-key"),
    )
    monkeypatch.setattr("app.main.get_settings", lambda: sec_settings)
    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as client:
            # Read-only GET succeeds and carries security headers
            r_get = client.get("/api/v1/repositories")
            assert r_get.status_code == 200
            assert r_get.headers["X-Content-Type-Options"] == "nosniff"
            assert r_get.headers["X-Frame-Options"] == "DENY"
            assert r_get.headers["Cache-Control"] == "no-store"

            # Mutating POST without X-API-Key is rejected cleanly
            r_unauth = client.post(
                "/api/v1/repositories/validate",
                json={"url": "https://github.com/pallets/click"},
            )
            assert r_unauth.status_code == 401
            assert "super-secret-test-key" not in r_unauth.text

            # Mutating POST with wrong key is rejected
            r_wrong = client.post(
                "/api/v1/repositories/validate",
                headers={"X-API-Key": "wrong-key"},
                json={"url": "https://github.com/pallets/click"},
            )
            assert r_wrong.status_code == 401

            # Mutating POST with valid X-API-Key passes auth middleware (fails validation -> 400)
            r_auth = client.post(
                "/api/v1/repositories/validate",
                headers={"X-API-Key": "super-secret-test-key"},
                json={"url": "https://gitlab.com/invalid/host"},
            )
            assert r_auth.status_code == 400
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
