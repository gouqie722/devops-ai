"""Webhook inbox and GitLab verification for MR observations."""

import hashlib
import hmac
import json
import uuid
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.encryption import CredentialCipher, DecryptionError
from app.core.errors import AppError, Forbidden, NotFound
from app.integrations.gitlab.client import GitLabClient, GitLabError, GitLabErrorKind
from app.models import (
    AuditResult,
    AuditSource,
    MergeRequest,
    Project,
    User,
    WebhookEvent,
)
from app.schemas.delivery import MergeRequestOut
from app.services import audit, authorization, repository
from app.services.project import lock_project, secret_purpose

MAX_BODY = 1024 * 1024


async def authorize_hook(
    session: AsyncSession,
    cipher: CredentialCipher,
    project_id: uuid.UUID,
    provided: str | None,
) -> Project:
    owner = await session.get(Project, project_id)
    if owner is None or not owner.encrypted_webhook_secret or not provided:
        raise Forbidden("Webhook 验证失败")
    try:
        expected = cipher.decrypt(
            owner.encrypted_webhook_secret, purpose=secret_purpose(project_id)
        )
    except DecryptionError:
        raise Forbidden("Webhook 验证失败") from None
    if not hmac.compare_digest(expected.encode(), provided.encode()):
        raise Forbidden("Webhook 验证失败")
    return owner


def _is_iid(value: object) -> bool:
    return type(value) is int and 0 < value < 2**63


async def receive(
    session: AsyncSession,
    owner: Project,
    header: str,
    raw: bytes,
    external_event_id: str | None = None,
) -> bool:
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError
        gitlab_project = data.get("project")
        if (
            not isinstance(gitlab_project, dict)
            or not _is_iid(gitlab_project.get("id"))
            or gitlab_project["id"] != owner.gitlab_project_id
        ):
            raise Forbidden("Webhook 项目不匹配")
        kind = data.get("object_kind")
        if kind == "merge_request" and header == "Merge Request Hook":
            attrs = data.get("object_attributes")
            if not isinstance(attrs, dict):
                raise ValueError
            target = attrs.get("target_branch")
            state = attrs.get("state")
            if target not in repository.ENV_BRANCHES.values() or state not in (
                "opened",
                "closed",
                "locked",
                "merged",
            ):
                return False
            iid = attrs.get("iid")
            source = attrs.get("source_branch")
            last_commit = attrs.get("last_commit")
            head = last_commit.get("id") if isinstance(last_commit, dict) else None
            sha = repository.commit_sha(
                attrs.get("merge_commit_sha") or attrs.get("squash_commit_sha") or head
            )
            if (
                not _is_iid(iid)
                or not isinstance(source, str)
                or not 1 <= len(source) <= 255
                or (state == "merged" and sha is None)
            ):
                raise ValueError
            payload = {"iid": iid, "source": source, "target": target, "sha": sha, "state": state}
        elif kind == "push" and header == "Push Hook":
            ref = data.get("ref")
            if ref not in [f"refs/heads/{name}" for name in repository.ENV_BRANCHES.values()]:
                return False
            before = repository.commit_sha(data.get("before"))
            after = repository.commit_sha(data.get("after"))
            if before is None or after is None:
                raise ValueError
            payload = {"ref": ref, "before": before, "after": after}
        else:
            return False
    except ValueError, RecursionError:
        raise AppError(422, "INVALID_WEBHOOK", "Webhook 请求数据无效") from None

    identity = json.dumps([str(owner.id), kind, payload], sort_keys=True)
    try:
        event_id = uuid.UUID(external_event_id) if external_event_id else None
    except ValueError:
        event_id = None
    statement = insert(WebhookEvent).values(
        project_id=owner.id,
        external_event_id=event_id,
        kind=kind,
        payload=payload,
        dedupe_key=hashlib.sha256(identity.encode()).hexdigest(),
    )
    await session.execute(
        statement.on_duplicate_key_update(dedupe_key=statement.inserted.dedupe_key)
    )
    await session.commit()
    return True


async def get_merge_request(
    session: AsyncSession,
    actor: User,
    mr_id: uuid.UUID,
) -> MergeRequestOut:
    mr = await session.get(MergeRequest, mr_id)
    if mr is None:
        raise NotFound("合并请求不存在")
    owner = await authorization.require_project_access(session, actor, mr.project_id)
    response = MergeRequestOut(
        id=mr.id,
        project_id=mr.project_id,
        iteration_id=mr.iteration_id,
        gitlab_mr_iid=mr.gitlab_mr_iid,
        source_branch=mr.source_branch,
        target_branch=mr.target_branch,
        merged_commit_sha=mr.merged_commit_sha,
        status=mr.status,
        gitlab_url=f"{owner.repository_url.removesuffix('.git')}/-/merge_requests/{mr.gitlab_mr_iid}",
    )
    return response


async def verify_merge_request(
    session: AsyncSession,
    client: GitLabClient,
    project_id: uuid.UUID,
    iid: int,
    *,
    expected_event: dict[str, Any] | None = None,
) -> MergeRequest | None:
    """Shared verification used for a stored MR event or a reconciliation query."""
    owner = await session.get(Project, project_id)
    if owner is None:
        raise NotFound("项目不存在")
    remote_id = owner.gitlab_project_id
    await session.commit()
    remote = await client.get_merge_request(remote_id, iid)
    source, target = remote.get("source_branch"), remote.get("target_branch")
    state = remote.get("state")
    sha = repository.commit_sha(remote.get("merge_commit_sha") or remote.get("squash_commit_sha"))
    if state == "merged" and sha is None and isinstance(target, str):
        head = repository.commit_sha(remote.get("sha"))
        if head:
            target_head = repository.commit_sha(
                (await client.get_commit(remote_id, target)).get("id")
            )
            if target_head and (
                target_head == head or await client.merge_base(remote_id, head, target_head) == head
            ):
                sha = head
    if (
        remote.get("iid") != iid
        or remote.get("target_project_id") != remote_id
        or not isinstance(source, str)
        or not 1 <= len(source) <= 255
        or target not in repository.ENV_BRANCHES.values()
        or state not in ("opened", "closed", "locked", "merged")
        or (state == "merged" and not sha)
    ):
        raise GitLabError(GitLabErrorKind.UNEXPECTED_RESPONSE)
    if expected_event and (
        expected_event.get("source") != source
        or expected_event.get("target") != target
        or (
            expected_event.get("state") == "merged"
            and (state != "merged" or expected_event.get("sha") != sha)
        )
    ):
        return None

    await lock_project(session, project_id)
    row = await session.scalar(
        select(MergeRequest).where(
            MergeRequest.project_id == project_id,
            MergeRequest.gitlab_mr_iid == iid,
        )
    )
    if row is not None and (
        row.status == "merged" or row.source_branch != source or row.target_branch != target
    ):
        await session.commit()
        return row
    if row is None:
        row = MergeRequest(
            id=uuid.uuid4(),
            project_id=project_id,
            gitlab_mr_iid=iid,
            source_branch=source,
            target_branch=target,
        )
        session.add(row)
    if row.status != state or row.merged_commit_sha != sha:
        row.status = state
        row.merged_commit_sha = sha if state == "merged" else None
        audit.record(
            session,
            action="gitlab.mr.verify",
            resource_type="merge_request",
            resource_id=str(row.id),
            actor_user_id=None,
            result=AuditResult.SUCCESS,
            source=AuditSource.SYSTEM,
            detail={"iid": iid, "status": state},
        )
    await session.commit()
    return row


async def reconcile_pending_merge_requests(
    session: AsyncSession,
    client: GitLabClient,
    project_id: uuid.UUID,
    *,
    limit: int = 50,
) -> int:
    events = list(
        await session.scalars(
            select(WebhookEvent)
            .where(
                WebhookEvent.project_id == project_id,
                WebhookEvent.kind == "merge_request",
                WebhookEvent.status == "PENDING",
            )
            .order_by(WebhookEvent.created_at, WebhookEvent.id)
            .limit(limit)
        )
    )
    iids = list(
        await session.scalars(
            select(MergeRequest.gitlab_mr_iid)
            .where(
                MergeRequest.project_id == project_id, MergeRequest.status.in_(("opened", "locked"))
            )
            .order_by(MergeRequest.updated_at, MergeRequest.id)
            .limit(limit)
        )
    )
    await session.commit()
    for event in events:
        mr = await verify_merge_request(
            session,
            client,
            project_id,
            event.payload["iid"],
            expected_event=event.payload,
        )
        await session.execute(
            update(WebhookEvent)
            .where(WebhookEvent.id == event.id, WebhookEvent.status == "PENDING")
            .values(status="VERIFIED" if mr is not None else "MISMATCH")
        )
        await session.commit()
    for iid in iids:
        await verify_merge_request(session, client, project_id, iid)
    return len(events) + len(iids)
