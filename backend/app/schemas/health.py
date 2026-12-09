from typing import Literal

from pydantic import BaseModel

ComponentStatus = Literal["ok", "error"]


class LiveOut(BaseModel):
    status: Literal["ok"]


class HealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    components: dict[str, ComponentStatus]
    version: str
