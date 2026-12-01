"""Phase 2 REST API routes: static analysis, traceability, and maintenance hotspots."""

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from app.analysis.snapshot_service import SnapshotAnalysisService
from app.api.dependencies import DBSession, get_repo_or_404
from app.hotspots.service import compute_maintenance_hotspots, get_static_complexity_trends
from app.models.entities import IssuePRLink
from app.schemas.phase2 import LinkAuditRequest, StaticAnalysisRunRequest
from app.traceability.engine import TraceabilityEngine

router = APIRouter(prefix="/api/v1", tags=["Phase 2 Intelligence"])


@router.post("/repositories/{repo_id}/static-analysis/run")
def run_static_analysis(
    repo_id: int,
    db: DBSession,
    payload: StaticAnalysisRunRequest | None = None,
) -> dict[str, Any]:
    """Run hybrid static analysis (Radon + AST + Tree-sitter fallback) on historical snapshots."""
    repo = get_repo_or_404(db, repo_id)
    req = payload or StaticAnalysisRunRequest()
    svc = SnapshotAnalysisService(db=db)
    try:
        return svc.run_historical_snapshots(
            repo=repo,
            max_snapshots=req.max_snapshots,
            commit_sha=req.commit_sha,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/repositories/{repo_id}/static-analysis")
def get_static_analysis(repo_id: int, db: DBSession) -> dict[str, Any]:
    """Retrieve historical code complexity trends and latest snapshot file metrics."""
    repo = get_repo_or_404(db, repo_id)
    return get_static_complexity_trends(db=db, repo=repo)


@router.post("/repositories/{repo_id}/traceability/build")
def build_traceability(repo_id: int, db: DBSession) -> dict[str, Any]:
    """Build or refresh Issue -> PR -> Commit -> File confidence-scored links."""
    repo = get_repo_or_404(db, repo_id)
    engine = TraceabilityEngine(db=db)
    return engine.rebuild_traceability(repo)


@router.get("/repositories/{repo_id}/traceability")
def get_traceability(repo_id: int, db: DBSession) -> dict[str, Any]:
    """Retrieve stored traceability links, confidence distribution, and unmapped bug issues."""
    repo = get_repo_or_404(db, repo_id)
    engine = TraceabilityEngine(db=db)
    return engine.get_traceability_report(repo)


@router.patch("/traceability/links/{link_id}/audit")
def audit_traceability_link(
    link_id: int, payload: LinkAuditRequest, db: DBSession
) -> dict[str, Any]:
    """Manually confirm or reject a mapped Issue -> PR traceability link."""
    link = db.get(IssuePRLink, link_id)
    if link is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Traceability link id={link_id} not found.",
        )
    link.audit_status = payload.audit_status
    link.audit_notes = payload.audit_notes
    db.commit()
    db.refresh(link)
    return {
        "id": link.id,
        "audit_status": link.audit_status,
        "audit_notes": link.audit_notes,
        "confidence": link.confidence,
    }


@router.get("/repositories/{repo_id}/hotspots")
def get_maintenance_hotspots(
    repo_id: int,
    db: DBSession,
    python_only: bool = Query(default=True),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    """Compute evidence-backed historical maintenance hotspot rankings."""
    repo = get_repo_or_404(db, repo_id)
    return compute_maintenance_hotspots(
        db=db, repo=repo, python_only=python_only, limit=limit
    )
