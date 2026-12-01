"""Shared pytest fixtures for isolated DB and temporary local Git repositories."""

import subprocess
from collections.abc import Generator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import Base


@pytest.fixture()
def db_session(tmp_path: Path) -> Generator[Session, None, None]:
    """Provide an isolated SQLite database session per test."""
    db_file = tmp_path / "test.db"
    engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}
    )

    @event.listens_for(engine, "connect")
    def _pragmas(conn, _rec) -> None:
        cur = conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON;")
        cur.close()

    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def sample_git_repo(tmp_path: Path) -> Path:
    """Create a real local bare Git repository with multiple commits and file renames."""
    work = tmp_path / "work"
    bare = tmp_path / "sample.git"
    work.mkdir()

    def git(*args: str, cwd: Path = work, env_date: str | None = None) -> None:
        env = None
        if env_date:
            import os

            env = {
                **os.environ,
                "GIT_AUTHOR_DATE": env_date,
                "GIT_COMMITTER_DATE": env_date,
            }
        subprocess.run(["git", *args], cwd=str(cwd), check=True, env=env, capture_output=True)

    git("init", "-b", "main")
    git("config", "user.name", "Alice Dev")
    git("config", "user.email", "alice@example.org")

    (work / "core.py").write_text("def hello():\n    return 'hi'\n")
    git("add", "core.py")
    git("commit", "-m", "Initial commit", env_date="2025-01-10T10:00:00Z")

    git("config", "user.name", "Bob Maintainer")
    git("config", "user.email", "bob@example.org")
    (work / "core.py").write_text("def hello():\n    return 'hello world'\n\ndef bye():\n    return 'bye'\n")
    (work / "utils.py").write_text("VALUE = 42\n")
    git("add", "core.py", "utils.py")
    git("commit", "-m", "Add bye and utils (#1)", env_date="2025-02-15T12:00:00Z")

    git("mv", "utils.py", "helpers.py")
    git("commit", "-m", "Rename utils to helpers", env_date="2025-03-01T14:00:00Z")

    subprocess.run(
        ["git", "clone", "--bare", str(work), str(bare)], check=True, capture_output=True
    )
    return bare
