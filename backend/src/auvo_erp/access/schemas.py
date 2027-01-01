"""Schemas für Rollen, Gruppen und Rechte."""

import uuid

from pydantic import BaseModel, Field, field_validator


class PermissionOut(BaseModel):
    key: str
    label: str
    group: str
    module: str
    description: str


class RoleOut(BaseModel):
    id: uuid.UUID
    key: str
    name: str
    description: str | None
    is_system: bool
    permissions: list[str]
    user_count: int
    group_count: int


class _Named(BaseModel):
    @field_validator("name", check_fields=False)
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError("Bitte einen Namen angeben")
        return v


class RoleCreate(_Named):
    name: str = Field(max_length=100)
    description: str | None = None
    permissions: list[str] = Field(default_factory=list)


class RolePatch(_Named):
    name: str | None = Field(default=None, max_length=100)
    description: str | None = None
    permissions: list[str] | None = None


class GroupOut(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    member_ids: list[uuid.UUID]
    role_ids: list[uuid.UUID]


class GroupCreate(_Named):
    name: str = Field(max_length=100)
    description: str | None = None
    member_ids: list[uuid.UUID] = Field(default_factory=list)
    role_ids: list[uuid.UUID] = Field(default_factory=list)


class GroupPatch(_Named):
    name: str | None = Field(default=None, max_length=100)
    description: str | None = None
    member_ids: list[uuid.UUID] | None = None
    role_ids: list[uuid.UUID] | None = None


class UserAccess(BaseModel):
    role_ids: list[uuid.UUID]
    group_ids: list[uuid.UUID]
    # Wirksame Rechte (inklusive Muster wie "*.read")
    permissions: list[str]


class UserRolesIn(BaseModel):
    role_ids: list[uuid.UUID]
