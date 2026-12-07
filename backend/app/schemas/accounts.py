from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr, StringConstraints

Role = Literal["admin", "member"]
Theme = Literal["system", "light", "dark"]
TagMode = Literal["auto_flat", "match_only"]
Quota = Annotated[int, Field(ge=0, le=2**53 - 1, strict=True)]
Username = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        to_lower=True,
        min_length=1,
        max_length=64,
        pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$",
    ),
]
DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
Email = Annotated[EmailStr, Field(max_length=255)]
Language = Annotated[
    str, StringConstraints(max_length=16, pattern=r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")
]
NewPassword = Annotated[SecretStr, Field(min_length=10, max_length=256)]
ExistingPassword = Annotated[SecretStr, Field(min_length=1, max_length=256)]


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class NewAccount(InputModel):
    email: Email
    username: Username
    display_name: DisplayName
    password: NewPassword


class Login(InputModel):
    identifier: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)
    ]
    password: ExistingPassword


class Preferences(InputModel):
    display_name: DisplayName | None = None
    theme_preference: Theme | None = None
    preferred_lang: Language | None = None
    tag_auto_create_mode: TagMode | None = None
    current_password: ExistingPassword | None = None
    new_password: NewPassword | None = None


class UserCreate(NewAccount):
    role: Role = "member"
    daily_token_quota: Quota | None = None


class UserPatch(InputModel):
    email: Email | None = None
    username: Username | None = None
    display_name: DisplayName | None = None
    role: Role | None = None
    daily_token_quota: Quota | None = None
    is_active: bool | None = None
    password: NewPassword | None = None


class UserView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    username: str
    display_name: str
    role: Role
    is_active: bool
    has_local_password: bool
    daily_token_quota: int
    used_today: int = 0
    preferred_lang: str
    theme_preference: Theme
    tag_auto_create_mode: TagMode
    created_at: datetime
    updated_at: datetime
    last_login_at: datetime | None


class UserPage(BaseModel):
    items: list[UserView]
    total: int
    page: int
    page_size: int
    has_next: bool
