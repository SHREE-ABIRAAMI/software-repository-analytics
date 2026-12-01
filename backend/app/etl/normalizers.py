"""Validation, timestamp normalization, and record cleaning helpers for ETL."""

from datetime import UTC, datetime
from typing import Any


def parse_utc_datetime(raw: str | None) -> datetime | None:
    """Parse an ISO-8601 timestamp string into a UTC-aware datetime."""
    if not raw or not isinstance(raw, str):
        return None
    normalized = raw.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def extract_label_names(raw_labels: list[Any] | None) -> list[str]:
    """Normalize GitHub label objects or strings into deduplicated sorted names."""
    if not raw_labels:
        return []
    names: list[str] = []
    seen: set[str] = set()
    for item in raw_labels:
        if isinstance(item, dict):
            name = str(item.get("name") or "").strip()
        else:
            name = str(item or "").strip()
        if name and name not in seen:
            seen.add(name)
            names.append(name)
    return names


def clean_text(raw: str | None, max_len: int | None = None) -> str | None:
    """Strip NUL bytes and optionally truncate text cleanly."""
    if raw is None:
        return None
    cleaned = raw.replace("\x00", "").strip()
    if max_len is not None and len(cleaned) > max_len:
        return cleaned[:max_len]
    return cleaned
