from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from app.schemas.delivery import Input, Name, Output, ProjectOut

GitPath = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,254}$")]
Visibility = Literal["private", "internal", "public"]


class GroupCreate(Input):
    name: Name
    path: GitPath
    description: str = Field(default="", max_length=500)
    visibility: Visibility = "private"
    parent_id: int | None = Field(default=None, gt=0, lt=2**63)


class RepositoryCreate(Input):
    name: Name
    path: GitPath | None = None
    description: str = Field(default="", max_length=500)
    visibility: Visibility = "private"
    namespace_id: int | None = Field(default=None, gt=0, lt=2**63)


class GroupOut(Output):
    id: int
    name: str
    full_path: str
    web_url: str


class RepositoryCreated(Output):
    gitlab_project_id: int
    repository_url: str
    project: ProjectOut | None = None
    import_error: str | None = None
