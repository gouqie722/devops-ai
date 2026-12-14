"""Close the durable GitLab inbox loop and verify DEV commits before queuing."""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.integrations.gitlab.client import GitLabClient, GitLabError
from app.models import AuditResult, AuditSource, Iteration, MergeRequest, Project, WebhookEvent
from app.services import audit, gitlab_settings, repository, webhooks
from app.services.dev_pipeline import enqueue, verified_head, wants_dev_release
from app.services.project import lock_project

logger = logging.getLogger(__name__)


async def process_inbox(session: AsyncSession, ctx: gitlab_settings.GitLabContext) -> None:
    since = datetime.now(UTC) - timedelta(seconds=15)
    ids = list(
        await session.scalars(
            select(WebhookEvent.id)
            .where(
                WebhookEvent.status.in_(("PENDING", "VERIFIED")),
                (WebhookEvent.kind == "merge_request") | (WebhookEvent.created_at < since),
            )
            .order_by(WebhookEvent.created_at, WebhookEvent.id)
            .limit(40)
        )
    )
    if not ids:
        return
    client = await gitlab_settings.saved_client(session, ctx)
    await session.commit()
    for event_id in ids:
        try:
            event = await session.get(WebhookEvent, event_id)
            if event is not None and event.status in ("PENDING", "VERIFIED"):
                await process_event(session, client, event)
        except (AppError, GitLabError) as exc:
            await session.rollback()
            logger.warning(
                "Webhook %s deferred: %s", event_id, getattr(exc, "code", type(exc).__name__)
            )


async def verified_push(
    session: AsyncSession,
    client: GitLabClient,
    owner: Project,
    event: WebhookEvent,
) -> tuple[MergeRequest | None, str]:
    sha = event.payload.get("after")
    head = await client.get_commit(owner.gitlab_project_id, "dev")
    if repository.commit_sha(head.get("id")) != sha:
        return None, "SUPERSEDED"
    if sha == owner.release_baseline_sha:
        return None, "PROCESSED"
    existing = await session.scalar(
        select(MergeRequest)
        .where(
            MergeRequest.project_id == owner.id,
            MergeRequest.target_branch == "dev",
            MergeRequest.status == "merged",
            MergeRequest.merged_commit_sha == sha,
        )
        .limit(1)
    )
    if existing is not None:
        return existing, "PROCESSED"
    merged = await client.list_merge_requests(
        owner.gitlab_project_id,
        state="merged",
        target_branch="dev",
        updated_after=(event.created_at - timedelta(hours=1)).isoformat(),
    )
    for item in merged:
        candidate = item.get("merge_commit_sha") or item.get("squash_commit_sha") or item.get("sha")
        if candidate == sha and type(item.get("iid")) is int:
            mr = await webhooks.verify_merge_request(session, client, owner.id, item["iid"])
            if mr is not None and mr.merged_commit_sha == sha:
                return mr, "PROCESSED"
    return None, "UNVERIFIED_PUSH"


async def auto_marker(client: GitLabClient, owner: Project, mr: MergeRequest, head: str) -> bool:
    commit = await client.get_commit(owner.gitlab_project_id, head)
    if wants_dev_release(commit.get("message")):
        return True
    commits = await client.list_merge_request_commits(owner.gitlab_project_id, mr.gitlab_mr_iid)
    return any(wants_dev_release(item.get("message")) for item in commits)


async def process_event(
    session: AsyncSession,
    client: GitLabClient,
    event: WebhookEvent,
) -> None:
    owner = await session.get(Project, event.project_id)
    if owner is None:
        return
    await session.commit()
    marker = False
    disposition = "PROCESSED"
    mr = None
    if event.kind == "merge_request":
        mr = await webhooks.verify_merge_request(
            session,
            client,
            owner.id,
            event.payload["iid"],
            expected_event=event.payload,
        )
        if mr is None:
            disposition = "MISMATCH"
    elif event.kind == "push" and event.payload.get("ref") == "refs/heads/dev":
        mr, disposition = await verified_push(session, client, owner, event)

    if mr is not None and not (
        mr.status == "merged"
        and mr.target_branch == "dev"
        and mr.merged_commit_sha
        and mr.source_branch not in repository.ENV_BRANCHES.values()
    ):
        mr = None
        if event.kind == "push":
            disposition = "UNVERIFIED_PUSH"
    if mr is not None:
        commit = await client.get_commit(owner.gitlab_project_id, "dev")
        if repository.commit_sha(commit.get("id")) != mr.merged_commit_sha:
            disposition = "SUPERSEDED"
        else:
            marker = await auto_marker(client, owner, mr, mr.merged_commit_sha or "")
            if marker:
                head = await verified_head(client, owner.gitlab_project_id)
                if head != mr.merged_commit_sha:
                    disposition = "SUPERSEDED"

    owner = await lock_project(session, event.project_id)
    await session.refresh(event, with_for_update=True)
    if event.status not in ("PENDING", "VERIFIED"):
        await session.commit()
        return
    if disposition == "UNVERIFIED_PUSH":
        owner.blocked_reason = "检测到未经 MR 验证的 DEV Push"
        owner.readiness_status = "BLOCKED"
    if mr is not None and disposition == "PROCESSED" and mr.merged_commit_sha:
        iteration = (
            await session.get(Iteration, owner.active_iteration_id)
            if owner.active_iteration_id
            else None
        )
        if iteration is None or iteration.created_at > event.created_at:
            disposition = "NO_ACTIVE_DEV"
        elif marker:
            try:
                await enqueue(
                    session, owner, iteration.id, mr.merged_commit_sha, actor=None, merge_request=mr
                )
            except AppError as exc:
                disposition = exc.code[:16]
        elif mr.iteration_id is None:
            mr.iteration_id = iteration.id
    event.status = disposition[:16]
    if disposition in ("UNVERIFIED_PUSH", "NO_ACTIVE_DEV", "MISMATCH"):
        audit.record(
            session,
            action="dev.webhook.reject",
            resource_type="project",
            resource_id=str(owner.id),
            actor_user_id=None,
            result=AuditResult.FAILURE,
            source=AuditSource.WEBHOOK,
            detail={"reason": disposition},
        )
    await session.commit()
