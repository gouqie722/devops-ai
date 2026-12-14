"""Append-only JSON lines with byte offsets for task log replay."""

import asyncio
import json
import logging
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger("uvicorn.error")
TOKEN = re.compile(r"(?:glpat-|github_pat_|gh[pousr]_)[A-Za-z0-9_.-]{10,}")
LogEvent = dict[str, Any]


class TaskLog:
    def __init__(self, root: str, task_id: uuid.UUID) -> None:
        self.path = Path(root) / f"{task_id}.log"
        self.task_id = task_id
        self.secrets: set[str] = set()

    def _append(self, payload: bytes) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("ab") as stream:
            stream.write(payload)

    async def emit(self, message: str, *, event: str = "task.log", **details: str) -> None:
        for secret in sorted(self.secrets, key=len, reverse=True):
            if secret:
                message = message.replace(secret, "[REDACTED]")
        message = TOKEN.sub("[REDACTED]", message).strip()[:8000]
        if not message:
            return
        payload = {
            "event": event,
            "message": message,
            "time": datetime.now(UTC).isoformat(),
            **details,
        }
        await asyncio.to_thread(
            self._append, (json.dumps(payload, ensure_ascii=False) + "\n").encode()
        )
        logger.info("task_id=%s %s", self.task_id, message)


def read_events(
    root: str, task_id: uuid.UUID, offset: int, limit: int = 100
) -> tuple[list[LogEvent], int]:
    path = Path(root) / f"{task_id}.log"
    entries: list[LogEvent] = []
    try:
        with path.open("rb") as stream:
            offset = stream.seek(min(max(offset, 0), path.stat().st_size))
            while len(entries) < limit:
                line = stream.readline()
                if not line.endswith(b"\n"):
                    break
                offset = stream.tell()
                try:
                    entries.append({**json.loads(line), "id": offset})
                except ValueError, TypeError:
                    continue
    except FileNotFoundError:
        return [], 0
    return entries, offset
