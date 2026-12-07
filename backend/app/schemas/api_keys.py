from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, SecretStr, field_serializer

from app.schemas.accounts import DisplayName, InputModel

ApiKeyScope = Literal[
    "read:articles",
    "write:articles",
    "read:sources",
    "write:sources",
    "read:reports",
    "write:reports",
    "mcp",
]
ApiKeyStatus = Literal["active", "expired", "revoked"]


class ApiKeyCreate(InputModel):
    name: DisplayName
    scopes: Annotated[list[ApiKeyScope], Field(min_length=1, max_length=7)]
    expires_at: AwareDatetime | None = None


class ApiKeyView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    key_prefix: str
    scopes: list[ApiKeyScope]
    status: ApiKeyStatus
    created_at: datetime
    expires_at: datetime | None
    last_used_at: datetime | None
    last_used_ip: str | None
    revoked_at: datetime | None


class ApiKeyCreated(ApiKeyView):
    secret_key: SecretStr

    @field_serializer("secret_key", when_used="json")
    def reveal_secret(self, secret: SecretStr) -> str:
        return secret.get_secret_value()
