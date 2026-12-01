"""Pydantic schemas for Phase 2 static analysis, traceability, and hotspot APIs."""

from typing import Literal

from pydantic import BaseModel, Field


class StaticAnalysisRunRequest(BaseModel):
    """Parameters for historical snapshot static code analysis."""

    max_snapshots: int = Field(default=5, ge=1, le=20)
    commit_sha: str | None = Field(default=None, min_length=7, max_length=40)


class LinkAuditRequest(BaseModel):
    """Manual audit verdict for an Issue -> PR traceability link."""

    audit_status: Literal["unreviewed", "confirmed", "rejected"]
    audit_notes: str | None = Field(default=None, max_length=1000)
