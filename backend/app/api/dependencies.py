"""Shared FastAPI dependencies for DB sessions and repository lookup."""

from typing import Annotated

from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.entities import Repository

DBSession = Annotated[Session, Depends(get_db)]


def get_repo_or_404(db: Session, repo_id: int) -> Repository:
    """Fetch a Repository by primary key or raise HTTP 404."""
    repo = db.get(Repository, repo_id)
    if repo is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository with id={repo_id} not found.",
        )
    return repo

