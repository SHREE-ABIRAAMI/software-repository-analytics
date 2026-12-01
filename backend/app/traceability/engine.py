"""Confidence-scored Issue -> PR -> Commit -> Modified File traceability engine."""

import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.ingestion.git_client import GitRepoClient
from app.models.entities import (
    ChangedFile,
    Commit,
    Issue,
    IssueCommitLink,
    IssuePRLink,
    PullRequest,
    PullRequestCommit,
    Repository,
)

BUG_LABEL_KEYWORDS = ("bug", "defect", "regression")
CLOSING_REF_RE = re.compile(
    r"(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s*#(\d+)", re.IGNORECASE
)
ANY_HASH_REF_RE = re.compile(r"#(\d+)")
BLAST_RADIUS_WARNING_FILES = 25


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def is_bug_labeled(labels: list[str] | None) -> bool:
    """Return True if any label matches known bug/defect/regression markers."""
    if not labels:
        return False
    return any(any(kw in lbl.lower() for kw in BUG_LABEL_KEYWORDS) for lbl in labels)


class TraceabilityEngine:
    """Builds, scores, stores, and audits Issue -> PR -> Commit -> File evidence chains."""

    def __init__(self, db: Session, git_client: GitRepoClient | None = None) -> None:
        self.db = db
        settings = get_settings()
        self.git = git_client or GitRepoClient(settings.repos_cache_dir)

    def rebuild_traceability(self, repo: Repository) -> dict[str, Any]:
        """Recompute confidence-scored Issue->PR and Issue->Commit links for a repository.

        Preserves existing manual audit statuses/notes on matching (issue_id, pr_id) links.
        """
        existing_audits = {
            (lnk.issue_id, lnk.pr_id): (lnk.audit_status, lnk.audit_notes)
            for lnk in self.db.scalars(
                select(IssuePRLink).where(IssuePRLink.repository_id == repo.id)
            ).all()
            if lnk.audit_status != "unreviewed" or lnk.audit_notes
        }

        self.db.execute(delete(IssuePRLink).where(IssuePRLink.repository_id == repo.id))
        self.db.execute(delete(IssueCommitLink).where(IssueCommitLink.repository_id == repo.id))
        self.db.flush()

        issues = {
            iss.number: iss
            for iss in self.db.scalars(
                select(Issue).where(Issue.repository_id == repo.id)
            ).all()
        }
        prs = self.db.scalars(
            select(PullRequest).where(PullRequest.repository_id == repo.id)
        ).all()
        commits = self.db.scalars(
            select(Commit).where(Commit.repository_id == repo.id)
        ).all()
        commit_by_id = {c.id: c for c in commits}
        commit_by_sha = {c.sha: c for c in commits}

        pr_commits_by_pr: dict[int, list[PullRequestCommit]] = defaultdict(list)
        for prc in self.db.scalars(
            select(PullRequestCommit)
            .join(PullRequest, PullRequest.id == PullRequestCommit.pr_id)
            .where(PullRequest.repository_id == repo.id)
        ).all():
            pr_commits_by_pr[prc.pr_id].append(prc)

        changed_files_by_commit: dict[int, list[ChangedFile]] = defaultdict(list)
        for cf in self.db.scalars(
            select(ChangedFile).where(ChangedFile.repository_id == repo.id)
        ).all():
            changed_files_by_commit[cf.commit_id].append(cf)

        linked_pr_commit_ids: set[int] = set()
        pr_links_created = 0
        repo_dir = self.git.repo_dir_for(repo.full_name)
        merge_files_cache: dict[str, list[str]] = {}

        for pr in prs:
            text = f"{pr.title or ''}\n{pr.body or ''}"
            closing_nums = {int(m.group(1)) for m in CLOSING_REF_RE.finditer(text)}
            any_nums = {int(m.group(1)) for m in ANY_HASH_REF_RE.finditer(text)}
            candidate_nums = closing_nums | any_nums
            if not candidate_nums:
                continue

            # Resolve commits & changed files for this PR (including 2-parent merge commits)
            pr_commit_ids: list[int] = []
            for prc in pr_commits_by_pr.get(pr.id, []):
                if prc.commit_id and prc.commit_id in commit_by_id:
                    pr_commit_ids.append(prc.commit_id)
                elif prc.commit_sha in commit_by_sha:
                    pr_commit_ids.append(commit_by_sha[prc.commit_sha].id)
            if pr.merge_commit_sha and pr.merge_commit_sha in commit_by_sha:
                cid = commit_by_sha[pr.merge_commit_sha].id
                if cid not in pr_commit_ids:
                    pr_commit_ids.append(cid)

            pr_file_paths: list[str] = []
            seen_pr_paths: set[str] = set()
            for cid in pr_commit_ids:
                cfs = changed_files_by_commit.get(cid, [])
                if cfs:
                    for cf in cfs:
                        if cf.file_path not in seen_pr_paths:
                            seen_pr_paths.add(cf.file_path)
                            pr_file_paths.append(cf.file_path)
                else:
                    commit_obj = commit_by_id.get(cid)
                    if commit_obj and commit_obj.is_merge:
                        if commit_obj.sha not in merge_files_cache:
                            merge_files_cache[commit_obj.sha] = self.git.get_merge_commit_files(
                                repo_dir, commit_obj.sha
                            )
                        for fpath in merge_files_cache[commit_obj.sha]:
                            if fpath not in seen_pr_paths:
                                seen_pr_paths.add(fpath)
                                pr_file_paths.append(fpath)

            pr_files_count = len(pr_file_paths)
            has_file_evidence = len(pr_commit_ids) > 0 and pr_files_count > 0

            for num in sorted(candidate_nums):
                issue = issues.get(num)
                if issue is None:
                    continue

                is_bug = is_bug_labeled(issue.labels)
                has_closing_kw = num in closing_nums
                evidence: list[str] = []
                if is_bug:
                    evidence.append("bug_labeled_issue")
                if has_closing_kw:
                    evidence.append("closing_keyword_in_pr")
                else:
                    evidence.append("issue_hash_reference_in_pr")
                if pr.is_merged:
                    evidence.append("pr_merged")
                if pr_commit_ids:
                    evidence.append(f"linked_commits:{len(pr_commit_ids)}")
                if pr_files_count > 0:
                    evidence.append(f"changed_files:{pr_files_count}")
                if pr_files_count > BLAST_RADIUS_WARNING_FILES:
                    evidence.append("large_blast_radius_warning")

                issue_created = _utc(issue.created_at)
                pr_merged = _utc(pr.merged_at)

                confidence = "low"
                acceptance_reason: str | None = None
                rejection_reason: str | None = None

                if not pr.is_merged:
                    confidence = "rejected"
                    rejection_reason = "Pull request was not merged."
                elif issue_created and pr_merged and pr_merged < (issue_created - timedelta(days=1)):
                    confidence = "rejected"
                    rejection_reason = (
                        "PR merged more than 1 day before issue creation (likely unrelated reference)."
                    )
                elif is_bug and has_closing_kw and has_file_evidence:
                    confidence = "high"
                    acceptance_reason = (
                        "Bug-labeled issue with merged PR, explicit closing reference, valid timeline, and local file changes."
                    )
                    linked_pr_commit_ids.update(pr_commit_ids)
                elif has_closing_kw and has_file_evidence:
                    confidence = "medium"
                    acceptance_reason = (
                        "Non-bug issue with merged PR, closing reference, and file-change evidence."
                    )
                    linked_pr_commit_ids.update(pr_commit_ids)
                elif is_bug and (has_file_evidence or has_closing_kw):
                    confidence = "medium"
                    acceptance_reason = (
                        "Partial bug-issue linkage (merged PR mentions issue or lacks full local file linkage)."
                    )
                    linked_pr_commit_ids.update(pr_commit_ids)
                else:
                    confidence = "low"
                    acceptance_reason = "Weak non-closing hash reference without full bug/file corroboration."

                audit_status, audit_notes = existing_audits.get(
                    (issue.id, pr.id), ("unreviewed", None)
                )
                self.db.add(
                    IssuePRLink(
                        repository_id=repo.id,
                        issue_id=issue.id,
                        pr_id=pr.id,
                        is_bug_issue=is_bug,
                        confidence=confidence,
                        evidence=evidence,
                        modified_files=pr_file_paths[:100],
                        acceptance_reason=acceptance_reason,
                        rejection_reason=rejection_reason,
                        audit_status=audit_status,
                        audit_notes=audit_notes,
                    )
                )
                pr_links_created += 1

        # Secondary direct commit-message references (only for commits not already covered via PR)
        commit_links_created = 0
        for commit in commits:
            if commit.id in linked_pr_commit_ids:
                continue
            msg = commit.message or ""
            closing_nums = {int(m.group(1)) for m in CLOSING_REF_RE.finditer(msg)}
            any_nums = {int(m.group(1)) for m in ANY_HASH_REF_RE.finditer(msg)}
            for num in sorted(closing_nums | any_nums):
                issue = issues.get(num)
                if issue is None:
                    continue
                is_bug = is_bug_labeled(issue.labels)
                issue_created = _utc(issue.created_at)
                commit_at = _utc(commit.authored_at)
                if issue_created and commit_at and commit_at < (issue_created - timedelta(days=1)):
                    continue
                conf = "medium" if (is_bug and num in closing_nums) else "low"
                ev = ["commit_message_closing_ref" if num in closing_nums else "commit_message_hash_ref"]
                if is_bug:
                    ev.append("bug_labeled_issue")
                self.db.add(
                    IssueCommitLink(
                        repository_id=repo.id,
                        issue_id=issue.id,
                        commit_id=commit.id,
                        is_bug_issue=is_bug,
                        confidence=conf,
                        evidence=ev,
                        acceptance_reason=(
                            "Direct commit message reference without merged PR record; secondary evidence only."
                        ),
                    )
                )
                commit_links_created += 1

        self.db.commit()
        return self.get_traceability_report(repo)

    def get_traceability_report(self, repo: Repository) -> dict[str, Any]:
        """Return full Issue -> PR -> Commit -> File traceability report and confidence stats."""
        issues = self.db.scalars(
            select(Issue).where(Issue.repository_id == repo.id)
        ).all()
        issue_by_id = {i.id: i for i in issues}
        prs = {
            p.id: p
            for p in self.db.scalars(
                select(PullRequest).where(PullRequest.repository_id == repo.id)
            ).all()
        }
        commits = {
            c.id: c
            for c in self.db.scalars(
                select(Commit).where(Commit.repository_id == repo.id)
            ).all()
        }
        commit_by_sha = {c.sha: c for c in commits.values()}

        pr_commits_by_pr: dict[int, list[int]] = defaultdict(list)
        for prc in self.db.scalars(
            select(PullRequestCommit)
            .join(PullRequest, PullRequest.id == PullRequestCommit.pr_id)
            .where(PullRequest.repository_id == repo.id)
        ).all():
            cid = prc.commit_id or (commit_by_sha[prc.commit_sha].id if prc.commit_sha in commit_by_sha else None)
            if cid:
                pr_commits_by_pr[prc.pr_id].append(cid)
        for pr in prs.values():
            if pr.merge_commit_sha and pr.merge_commit_sha in commit_by_sha:
                cid = commit_by_sha[pr.merge_commit_sha].id
                if cid not in pr_commits_by_pr[pr.id]:
                    pr_commits_by_pr[pr.id].append(cid)

        files_by_commit: dict[int, list[ChangedFile]] = defaultdict(list)
        for cf in self.db.scalars(
            select(ChangedFile).where(ChangedFile.repository_id == repo.id)
        ).all():
            files_by_commit[cf.commit_id].append(cf)

        links = self.db.scalars(
            select(IssuePRLink)
            .where(IssuePRLink.repository_id == repo.id)
            .order_by(IssuePRLink.id.desc())
        ).all()
        commit_links = self.db.scalars(
            select(IssueCommitLink).where(IssueCommitLink.repository_id == repo.id)
        ).all()

        conf_dist = {"high": 0, "medium": 0, "low": 0, "rejected": 0}
        audit_dist = {"unreviewed": 0, "confirmed": 0, "rejected": 0}
        mapped_bug_issue_ids: set[int] = set()
        link_items: list[dict[str, Any]] = []

        for lnk in links:
            conf_dist[lnk.confidence] = conf_dist.get(lnk.confidence, 0) + 1
            audit_dist[lnk.audit_status] = audit_dist.get(lnk.audit_status, 0) + 1
            iss = issue_by_id.get(lnk.issue_id)
            pr = prs.get(lnk.pr_id)
            if not iss or not pr:
                continue
            if lnk.is_bug_issue and lnk.confidence in ("high", "medium"):
                mapped_bug_issue_ids.add(iss.id)

            cids = pr_commits_by_pr.get(pr.id, [])
            file_paths = list(lnk.modified_files or [])
            if not file_paths:
                seen_paths: set[str] = set()
                for cid in cids:
                    for cf in files_by_commit.get(cid, []):
                        if cf.file_path not in seen_paths:
                            seen_paths.add(cf.file_path)
                            file_paths.append(cf.file_path)

            link_items.append(
                {
                    "id": lnk.id,
                    "issue_number": iss.number,
                    "issue_title": iss.title,
                    "issue_labels": iss.labels,
                    "is_bug_issue": lnk.is_bug_issue,
                    "pr_number": pr.number,
                    "pr_title": pr.title,
                    "pr_merged_at": pr.merged_at.isoformat() if pr.merged_at else None,
                    "commit_shas": [commits[cid].sha for cid in cids if cid in commits],
                    "modified_files": file_paths[:50],
                    "modified_files_count": len(file_paths),
                    "confidence": lnk.confidence,
                    "evidence": lnk.evidence,
                    "acceptance_reason": lnk.acceptance_reason,
                    "rejection_reason": lnk.rejection_reason,
                    "audit_status": lnk.audit_status,
                    "audit_notes": lnk.audit_notes,
                    "ml_label_eligible": (
                        lnk.is_bug_issue
                        and lnk.confidence == "high"
                        and lnk.audit_status != "rejected"
                    ),
                }
            )

        bug_issues = [i for i in issues if is_bug_labeled(i.labels)]
        unmapped_bugs = [
            {
                "issue_number": i.number,
                "title": i.title,
                "state": i.state,
                "labels": i.labels,
                "created_at": i.created_at.isoformat(),
            }
            for i in bug_issues
            if i.id not in mapped_bug_issue_ids
        ]

        return {
            "repository_id": repo.id,
            "summary": {
                "total_issues": len(issues),
                "bug_labeled_issues": len(bug_issues),
                "total_pr_links": len(links),
                "direct_commit_links": len(commit_links),
                "confidence_distribution": conf_dist,
                "audit_distribution": audit_dist,
                "mapped_bug_issues": len(mapped_bug_issue_ids),
                "unmapped_bug_issues": len(unmapped_bugs),
            },
            "links": link_items,
            "direct_commit_links": [
                {
                    "id": cl.id,
                    "issue_number": issue_by_id[cl.issue_id].number if cl.issue_id in issue_by_id else None,
                    "commit_sha": commits[cl.commit_id].sha if cl.commit_id in commits else None,
                    "commit_message": commits[cl.commit_id].message if cl.commit_id in commits else None,
                    "is_bug_issue": cl.is_bug_issue,
                    "confidence": cl.confidence,
                    "evidence": cl.evidence,
                }
                for cl in commit_links[:50]
            ],
            "unmapped_bug_issues_sample": unmapped_bugs[:25],
        }
