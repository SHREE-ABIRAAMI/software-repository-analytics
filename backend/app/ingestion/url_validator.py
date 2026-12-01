"""Validation and parsing of public GitHub repository URLs."""

import re
from dataclasses import dataclass
from urllib.parse import urlparse

OWNER_REPO_SEGMENT_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?$")


class InvalidGitHubURLError(ValueError):
    """Raised when a user-supplied URL is not a valid public GitHub repository URL."""


@dataclass(frozen=True)
class ParsedGitHubRepo:
    """Normalized GitHub owner, repository name, and canonical HTTPS URL."""

    owner: str
    name: str

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.name}"

    @property
    def html_url(self) -> str:
        return f"https://github.com/{self.owner}/{self.name}"

    @property
    def clone_url(self) -> str:
        return f"https://github.com/{self.owner}/{self.name}.git"


def parse_github_repo_url(raw_url: str) -> ParsedGitHubRepo:
    """Validate and parse a public GitHub repository URL.

    Accepts forms like ``https://github.com/pallets/click`` or
    ``https://github.com/pallets/click.git`` and rejects non-GitHub hosts,
    embedded credentials, or invalid owner/repo path structures.
    """
    cleaned = (raw_url or "").strip()
    if not cleaned:
        raise InvalidGitHubURLError("Repository URL must not be empty.")

    if "://" not in cleaned and cleaned.lower().startswith("github.com/"):
        cleaned = f"https://{cleaned}"

    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https"):
        raise InvalidGitHubURLError("Repository URL must use http or https scheme.")
    if parsed.netloc.lower() not in ("github.com", "www.github.com"):
        raise InvalidGitHubURLError("Only public github.com repository URLs are supported.")
    if parsed.username or parsed.password:
        raise InvalidGitHubURLError("Repository URL must not contain credentials.")

    parts = [p for p in parsed.path.strip("/").split("/") if p]
    if len(parts) != 2:
        raise InvalidGitHubURLError(
            "URL must point directly to a repository (e.g. https://github.com/owner/repo)."
        )

    owner, repo = parts[0], parts[1]
    repo = repo.removesuffix(".git")

    if not OWNER_REPO_SEGMENT_RE.match(owner) or not OWNER_REPO_SEGMENT_RE.match(repo):
        raise InvalidGitHubURLError("Invalid GitHub owner or repository name.")

    return ParsedGitHubRepo(owner=owner, name=repo)
