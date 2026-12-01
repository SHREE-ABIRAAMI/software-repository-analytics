"""Resilient async GitHub REST API client with ETag caching and rate-limit handling."""

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class GitHubAPIError(RuntimeError):
    """Base error for GitHub REST API failures."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class GitHubRepoNotFoundError(GitHubAPIError):
    """Raised when the repository does not exist or is private."""


class GitHubRateLimitError(GitHubAPIError):
    """Raised when GitHub API quota is exhausted."""

    def __init__(self, reset_at: datetime | None = None) -> None:
        msg = "GitHub API rate limit exceeded."
        if reset_at is not None:
            msg += f" Resets at {reset_at.isoformat()}."
        super().__init__(msg, status_code=429)
        self.reset_at = reset_at


@dataclass
class PageResult:
    """Result of a conditional paginated fetch."""

    items: list[dict[str, Any]]
    etag: str | None
    not_modified: bool
    truncated_by_cap: bool
    rate_remaining: int | None


class GitHubClient:
    """Read-only GitHub REST API v3 client."""

    BASE_URL = "https://api.github.com"

    def __init__(self, token: str | None = None, timeout: int | None = None) -> None:
        settings = get_settings()
        resolved_token = token
        if resolved_token is None and settings.github_token is not None:
            resolved_token = settings.github_token.get_secret_value()
        self._timeout = timeout or settings.github_api_timeout_seconds
        self._headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "RepoAnalytics/0.1",
        }
        if resolved_token:
            self._headers["Authorization"] = f"Bearer {resolved_token}"
        self.authenticated = bool(resolved_token)

    async def _request(
        self,
        client: httpx.AsyncClient,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        etag: str | None = None,
        max_retries: int = 3,
    ) -> httpx.Response:
        headers = dict(self._headers)
        if etag:
            headers["If-None-Match"] = etag

        url = path if path.startswith("http") else f"{self.BASE_URL}{path}"
        last_exc: Exception | None = None

        for attempt in range(max_retries):
            try:
                resp = await client.request(method, url, params=params, headers=headers)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                await asyncio.sleep(min(2**attempt, 8))
                continue

            if resp.status_code in (403, 429):
                rem = resp.headers.get("X-RateLimit-Remaining")
                if rem == "0" or resp.status_code == 429:
                    reset_ts = resp.headers.get("X-RateLimit-Reset")
                    reset_dt = (
                        datetime.fromtimestamp(int(reset_ts), tz=UTC)
                        if reset_ts and reset_ts.isdigit()
                        else None
                    )
                    raise GitHubRateLimitError(reset_at=reset_dt)

            if resp.status_code >= 500 and attempt < max_retries - 1:
                await asyncio.sleep(min(2**attempt, 8))
                continue

            return resp

        raise GitHubAPIError(f"GitHub request failed after retries: {last_exc}")

    @staticmethod
    def _parse_rate_remaining(resp: httpx.Response) -> int | None:
        raw = resp.headers.get("X-RateLimit-Remaining")
        return int(raw) if raw and raw.isdigit() else None

    async def get_rate_limit(self) -> dict[str, Any]:
        """Return current GitHub REST API rate-limit status."""
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await self._request(client, "GET", "/rate_limit")
            if resp.status_code != 200:
                raise GitHubAPIError("Unable to inspect GitHub rate limit.", resp.status_code)
            data = resp.json()
            core = data.get("resources", {}).get("core", {})
            return {
                "authenticated": self.authenticated,
                "limit": core.get("limit"),
                "remaining": core.get("remaining"),
                "reset_at": (
                    datetime.fromtimestamp(core["reset"], tz=UTC).isoformat()
                    if core.get("reset")
                    else None
                ),
            }

    async def get_repository(self, owner: str, name: str) -> dict[str, Any]:
        """Fetch repository metadata; raise GitHubRepoNotFoundError for private/missing repos."""
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await self._request(client, "GET", f"/repos/{owner}/{name}")
            if resp.status_code == 404:
                raise GitHubRepoNotFoundError(
                    f"Public repository '{owner}/{name}' was not found on GitHub.",
                    status_code=404,
                )
            if resp.status_code != 200:
                raise GitHubAPIError(
                    f"GitHub API error {resp.status_code} fetching repository metadata.",
                    status_code=resp.status_code,
                )
            payload = resp.json()
            if payload.get("private"):
                raise GitHubRepoNotFoundError("Only public repositories are supported.", 403)
            return payload

    async def fetch_paginated(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        etag: str | None = None,
        max_pages: int = 10,
    ) -> PageResult:
        """Fetch paginated list endpoint with ETag short-circuiting on page 1."""
        items: list[dict[str, Any]] = []
        current_url: str | None = path
        current_params = dict(params or {})
        current_params.setdefault("per_page", 100)
        page_1_etag: str | None = etag
        rate_remaining: int | None = None
        truncated = False

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            for page_idx in range(max_pages):
                resp = await self._request(
                    client,
                    "GET",
                    current_url,
                    params=current_params if page_idx == 0 else None,
                    etag=etag if page_idx == 0 else None,
                )
                rate_remaining = self._parse_rate_remaining(resp)

                if resp.status_code == 304 and page_idx == 0:
                    logger.info("ETag cache hit (304 Not Modified) for %s", path)
                    return PageResult(
                        items=[],
                        etag=etag,
                        not_modified=True,
                        truncated_by_cap=False,
                        rate_remaining=rate_remaining,
                    )

                if resp.status_code != 200:
                    raise GitHubAPIError(
                        f"GitHub API returned {resp.status_code} for {path}",
                        status_code=resp.status_code,
                    )

                if page_idx == 0:
                    page_1_etag = resp.headers.get("ETag")

                batch = resp.json()
                if not isinstance(batch, list) or not batch:
                    break
                items.extend(batch)

                next_link = resp.links.get("next", {}).get("url")
                if not next_link:
                    break
                if page_idx == max_pages - 1:
                    truncated = True
                    break
                current_url = next_link

        return PageResult(
            items=items,
            etag=page_1_etag,
            not_modified=False,
            truncated_by_cap=truncated,
            rate_remaining=rate_remaining,
        )
