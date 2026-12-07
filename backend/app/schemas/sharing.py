from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator

from app.schemas.accounts import InputModel
from app.schemas.sources import Health, Name, SourceType

PackName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
PackDescription = Annotated[str, StringConstraints(strip_whitespace=True, max_length=512)]
PackCategory = Annotated[str, StringConstraints(strip_whitespace=True, max_length=64)]
PackNote = Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)]
PackSourceIDs = Annotated[list[UUID], Field(min_length=1, max_length=50)]


class PackPatch(InputModel):
    name: PackName | None = None
    description: PackDescription | None = None
    category: PackCategory | None = None
    is_official: bool | None = None
    source_ids: PackSourceIDs | None = None
    notes: Annotated[dict[UUID, PackNote], Field(max_length=50)] | None = None

    @field_validator("name", "description", "category", "is_official", "source_ids", "notes")
    @classmethod
    def require_value(cls, value):
        if value is None:
            raise ValueError("此字段不能为空")
        return value

    @model_validator(mode="after")
    def notes_belong_to_sources(self):
        if self.notes and not self.notes.keys() <= set(self.source_ids or ()):
            raise ValueError("备注仅可应用于本次提交的源。")
        return self


class PackCreate(PackPatch):
    name: PackName
    description: PackDescription = ""
    category: PackCategory = ""
    is_official: bool = False
    source_ids: PackSourceIDs


class PackSubscribe(InputModel):
    group_id: UUID | None = None
    create_group_name: Name | None = None
    source_ids: PackSourceIDs | None = None

    @model_validator(mode="after")
    def exclusive_group(self):
        if self.group_id is not None and self.create_group_name is not None:
            raise ValueError("已有分组和新建分组只能选择一项。")
        return self


class PackSubscribeResult(BaseModel):
    subscribed: int
    existing: int
    skipped: int
    group_id: UUID | None


class PackSourceView(BaseModel):
    id: UUID
    title: str
    source_type: SourceType
    site_url: str | None
    feed_url: str | None
    health_status: Health
    note: str
    already_subscribed: bool


class PackView(BaseModel):
    id: UUID
    slug: str
    name: str
    description: str
    category: str
    is_official: bool
    created_by_user_id: UUID | None
    owner_display_name: str | None
    can_edit: bool
    source_count: int
    created_at: datetime
    updated_at: datetime


class PackDetail(PackView):
    items: list[PackSourceView]
