"""Tests for URL validation, Git parsing, and ETL normalizers."""

from datetime import UTC

import pytest

from app.etl.normalizers import clean_text, extract_label_names, parse_utc_datetime
from app.ingestion.git_client import GitRepoClient, hash_email, parse_git_rename_path
from app.ingestion.url_validator import InvalidGitHubURLError, parse_github_repo_url


def test_parse_valid_github_urls() -> None:
    p1 = parse_github_repo_url("https://github.com/pallets/click")
    assert p1.owner == "pallets"
    assert p1.name == "click"
    assert p1.full_name == "pallets/click"

    p2 = parse_github_repo_url("https://github.com/encode/httpx.git/")
    assert p2.full_name == "encode/httpx"

    p3 = parse_github_repo_url("github.com/psf/requests")
    assert p3.html_url == "https://github.com/psf/requests"


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "https://gitlab.com/org/repo",
        "https://github.com/onlyowner",
        "https://github.com/owner/repo/issues/1",
        "https://user:pass@github.com/owner/repo",
        "ftp://github.com/owner/repo",
    ],
)
def test_reject_invalid_github_urls(bad_url: str) -> None:
    with pytest.raises(InvalidGitHubURLError):
        parse_github_repo_url(bad_url)


def test_parse_git_rename_and_email_hash() -> None:
    new_p, old_p, ctype = parse_git_rename_path("src/{old.py => new.py}")
    assert (new_p, old_p, ctype) == ("src/new.py", "src/old.py", "R")

    plain_p, plain_old, plain_type = parse_git_rename_path("app/main.py")
    assert (plain_p, plain_old, plain_type) == ("app/main.py", None, "M")

    assert hash_email("Alice@Example.com") == hash_email("alice@example.com")
    assert len(hash_email("alice@example.com")) == 64


def test_normalizers() -> None:
    dt = parse_utc_datetime("2025-05-01T10:30:00Z")
    assert dt is not None
    assert dt.tzinfo == UTC
    assert parse_utc_datetime("not-a-date") is None

    labels = extract_label_names([{"name": "bug"}, {"name": "bug"}, {"name": "docs"}])
    assert labels == ["bug", "docs"]
    assert clean_text("hi\x00there ") == "hithere"


def test_git_repo_client_streams_real_commits(sample_git_repo, tmp_path) -> None:
    client = GitRepoClient(tmp_path / "cache")
    commits = list(client.iter_commits_numstat(sample_git_repo))
    assert len(commits) == 3
    shas = [c.sha for c in commits]
    # Incremental known_shas skips already-stored commits
    new_only = list(client.iter_commits_numstat(sample_git_repo, known_shas={shas[1], shas[2]}))
    assert len(new_only) == 1
    assert new_only[0].sha == shas[0]
    assert new_only[0].changes[0].change_type == "R"
    assert new_only[0].changes[0].file_path == "helpers.py"
    assert new_only[0].changes[0].previous_path == "utils.py"
