"""Local bare Git clone manager and streaming commit/numstat extractor."""

import hashlib
import logging
import re
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

logger = logging.getLogger(__name__)

# Matches git numstat brace renames like: src/{old.py => new.py} or {a => b}/file.py
BRACE_RENAME_RE = re.compile(r"^(.*)\{([^{}]*?) => ([^{}]*?)\}(.*)$")


class GitCommandError(RuntimeError):
    """Raised when a local git command fails."""


@dataclass
class RawFileChange:
    """Single file modification row extracted from git log --numstat."""

    file_path: str
    previous_path: str | None
    change_type: str
    additions: int | None
    deletions: int | None
    is_binary: bool


@dataclass
class RawCommitRecord:
    """Single commit record parsed from bare repository git log."""

    sha: str
    is_merge: bool
    author_name: str
    author_email_hash: str
    authored_at: datetime
    committed_at: datetime
    message: str
    changes: list[RawFileChange] = field(default_factory=list)


def hash_email(email: str) -> str:
    """Hash contributor email with SHA-256 to avoid storing raw PII emails."""
    normalized = (email or "").strip().lower()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def parse_git_rename_path(raw_path: str) -> tuple[str, str | None, str]:
    """Normalize git numstat path, extracting rename previous_path if present."""
    match = BRACE_RENAME_RE.match(raw_path)
    if match:
        prefix, old_mid, new_mid, suffix = match.groups()
        old_path = f"{prefix}{old_mid}{suffix}".replace("//", "/").strip("/")
        new_path = f"{prefix}{new_mid}{suffix}".replace("//", "/").strip("/")
        return new_path, old_path, "R"

    if " => " in raw_path:
        old_path, new_path = raw_path.split(" => ", 1)
        return new_path.strip(), old_path.strip(), "R"

    return raw_path.strip(), None, "M"


class GitRepoClient:
    """Manages bare Git mirrors and streams commit history without GitHub API cost."""

    COMMIT_PREFIX = "__REPOANALYTICS_COMMIT__|"

    def __init__(self, repos_cache_dir: Path) -> None:
        self.repos_cache_dir = repos_cache_dir
        self.repos_cache_dir.mkdir(parents=True, exist_ok=True)

    def repo_dir_for(self, full_name: str) -> Path:
        """Return safe local bare repository directory path."""
        safe = full_name.replace("/", "__")
        return self.repos_cache_dir / f"{safe}.git"

    def get_merge_commit_files(self, repo_dir: Path, commit_sha: str) -> list[str]:
        """Return net modified file paths for a merge commit via first-parent diff."""
        if not repo_dir.exists():
            return []
        proc = subprocess.run(
            [
                "git",
                "-C",
                str(repo_dir),
                "diff-tree",
                "--no-commit-id",
                "--name-only",
                "-r",
                "-m",
                "--first-parent",
                commit_sha,
            ],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0:
            return []
        return [line.strip() for line in proc.stdout.splitlines() if line.strip()]

    @staticmethod
    def _run_git(args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        proc = subprocess.run(
            ["git", *args],
            check=False,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0:
            raise GitCommandError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
        return proc

    def sync_bare_repo(self, clone_url: str, full_name: str) -> Path:
        """Clone a bare repository on first run or fetch incremental updates."""
        target = self.repo_dir_for(full_name)
        if target.exists():
            logger.info("Fetching updates for bare repo %s", full_name)
            self._run_git(["-C", str(target), "fetch", "--all", "--prune"])
        else:
            logger.info("Cloning bare repo %s into %s", full_name, target)
            self._run_git(["clone", "--bare", clone_url, str(target)])
        return target

    def iter_commits_numstat(
        self,
        repo_dir: Path,
        known_shas: set[str] | None = None,
    ) -> Iterator[RawCommitRecord]:
        """Stream commits with file numstat from HEAD, stopping on known SHAs if desired."""
        fmt = f"{self.COMMIT_PREFIX}%H|%P|%aN|%aE|%aI|%cI|%s"
        proc = subprocess.Popen(
            ["git", "-C", str(repo_dir), "log", "--numstat", f"--format={fmt}"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert proc.stdout is not None
        known = known_shas or set()
        current: RawCommitRecord | None = None
        skip_current = False

        try:
            for raw_line in proc.stdout:
                line = raw_line.rstrip("\r\n")
                if line.startswith(self.COMMIT_PREFIX):
                    if current is not None and not skip_current:
                        yield current

                    payload = line[len(self.COMMIT_PREFIX) :]
                    parts = payload.split("|", 6)
                    if len(parts) != 7:
                        current = None
                        skip_current = True
                        continue

                    sha, parents, author_name, author_email, authored_iso, committed_iso, subject = parts
                    if sha in known:
                        current = None
                        skip_current = True
                        continue

                    skip_current = False
                    parent_list = [p for p in parents.split(" ") if p]
                    current = RawCommitRecord(
                        sha=sha,
                        is_merge=len(parent_list) > 1,
                        author_name=author_name.strip(),
                        author_email_hash=hash_email(author_email),
                        authored_at=datetime.fromisoformat(authored_iso).astimezone(UTC),
                        committed_at=datetime.fromisoformat(committed_iso).astimezone(UTC),
                        message=subject,
                    )
                elif current is not None and not skip_current and "\t" in line:
                    cols = line.split("\t", 2)
                    if len(cols) != 3:
                        continue
                    add_raw, del_raw, path_raw = cols
                    is_binary = add_raw == "-" or del_raw == "-"
                    additions = None if is_binary else int(add_raw)
                    deletions = None if is_binary else int(del_raw)
                    new_path, prev_path, change_type = parse_git_rename_path(path_raw)
                    current.changes.append(
                        RawFileChange(
                            file_path=new_path,
                            previous_path=prev_path,
                            change_type=change_type,
                            additions=additions,
                            deletions=deletions,
                            is_binary=is_binary,
                        )
                    )

            if current is not None and not skip_current:
                yield current
        finally:
            proc.stdout.close()
            stderr_out = proc.stderr.read() if proc.stderr else ""
            if proc.stderr:
                proc.stderr.close()
            rc = proc.wait()
            if rc != 0:
                raise GitCommandError(f"git log --numstat failed ({rc}): {stderr_out.strip()}")
