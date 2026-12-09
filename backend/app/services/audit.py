"""Audit recording. Callers must only pass non-secret values in ``detail``."""

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.trace import get_trace_id
from app.models import AuditLog, AuditResult, AuditSource


def record(
    session: AsyncSession,
    *,
    action: str,
    resource_type: str,
    result: AuditResult,
    actor_user_id: uuid.UUID | None,
    source: AuditSource = AuditSource.USER,
    resource_id: str | None = None,
    detail: dict[str, Any] | None = None,
) -> AuditLog:
    """Add an audit row to the current transaction (committed together with the change)."""
    entry = AuditLog(
        actor_user_id=actor_user_id,
        source=source,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        result=result,
        trace_id=get_trace_id(),
        detail=detail or {},
    )
    session.add(entry)
    return entry
