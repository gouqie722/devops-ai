"""Run the Redis DEV workers or the MySQL outbox dispatcher."""

import argparse
import asyncio
import logging
import uuid
from typing import Any, cast

from redis.asyncio import Redis
from redis.exceptions import ResponseError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.db import create_engine, create_sessionmaker
from app.core.encryption import CredentialCipher
from app.core.redis import create_redis
from app.services import dev_webhooks, gitlab_settings, pipeline_runner, promotion, task_queue

logger = logging.getLogger(__name__)
Factory = async_sessionmaker[AsyncSession]


async def consume(
    factory: Factory,
    redis: Redis,
    settings: Settings,
    limits: pipeline_runner.PipelineLimits,
) -> None:
    consumer = uuid.uuid4().hex
    position = "0-0"
    while True:
        try:
            reclaimed = await redis.xautoclaim(
                task_queue.STREAM,
                task_queue.GROUP,
                consumer,
                min_idle_time=60_000,
                start_id=position,
                count=1,
            )
            position = reclaimed[0]
            messages = reclaimed[1]
            if not messages:
                streams = cast(
                    list[Any],
                    await redis.xreadgroup(
                        task_queue.GROUP,
                        consumer,
                        {task_queue.STREAM: ">"},
                        count=1,
                        block=1000,
                    ),
                )
                messages = [item for _, batch in streams for item in batch]
            for redis_id, message in messages:
                try:
                    task_id = uuid.UUID(message.get("task_id", ""))
                except ValueError, TypeError:
                    await redis.xack(task_queue.STREAM, task_queue.GROUP, redis_id)
                    continue
                async with factory() as session:
                    owned = await task_queue.claim(session, task_id)
                if owned:
                    await promotion.run(factory, settings, owned, limits)
                await redis.xack(task_queue.STREAM, task_queue.GROUP, redis_id)
                await redis.xdel(task_queue.STREAM, redis_id)
        except ResponseError as exc:
            if "NOGROUP" in str(exc):
                await ensure_group(redis)
                position = "0-0"
            else:
                logger.warning("Redis stream failed: %s", type(exc).__name__)
                await asyncio.sleep(3)
        except Exception as exc:
            logger.error("Worker stopped processing message: %s", type(exc).__name__)
            await asyncio.sleep(3)


async def ensure_group(redis: Redis) -> None:
    try:
        await redis.xgroup_create(task_queue.STREAM, task_queue.GROUP, id="0-0", mkstream=True)
    except ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise


async def outbox(factory: Factory, redis: Redis, settings: Settings) -> None:
    ctx = gitlab_settings.GitLabContext(
        settings.gitlab_base_url,
        CredentialCipher(settings.encryption_key_bytes),
    )
    while True:
        try:
            async with factory() as session:
                await task_queue.recover(session)
                await task_queue.dispatch(session, redis)
        except Exception as exc:
            logger.error("Outbox iteration failed: %s", type(exc).__name__)
        try:
            async with factory() as session:
                await dev_webhooks.process_inbox(session, ctx)
            await promotion.reconcile_unknown(factory, settings)
        except Exception as exc:
            logger.error("Webhook reconciliation failed: %s", type(exc).__name__)
        try:
            await promotion.create_pending_tags(factory, settings)
        except Exception as exc:
            logger.error("Release tag compensation failed: %s", type(exc).__name__)
        await asyncio.sleep(2)


async def main(role: str) -> None:
    settings = get_settings()
    engine = create_engine(settings)
    factory = create_sessionmaker(engine)
    redis = create_redis(settings)
    try:
        if role == "outbox":
            await outbox(factory, redis, settings)
        else:
            await ensure_group(redis)
            limits = pipeline_runner.PipelineLimits(
                build=asyncio.Semaphore(settings.build_concurrency),
                deploy=asyncio.Semaphore(settings.deploy_concurrency),
                control=asyncio.Semaphore(settings.control_concurrency),
            )
            consumers = (
                settings.build_concurrency
                + settings.deploy_concurrency
                + settings.control_concurrency
            )
            async with asyncio.TaskGroup() as group:
                for _ in range(consumers):
                    group.create_task(consume(factory, redis, settings, limits))
    finally:
        await redis.aclose()
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("role", choices=("worker", "outbox"))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    try:
        asyncio.run(main(args.role))
    except KeyboardInterrupt:
        pass
