import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Self

import sqlalchemy as sa
from pydantic import EmailStr, model_validator
from sqlmodel import Field, Relationship, SQLModel


def get_datetime_utc() -> datetime:
    return datetime.now(UTC)


class UserRole(StrEnum):
    admin = "admin"
    manager = "manager"
    member = "member"


# Shared properties
class UserBase(SQLModel):
    email: EmailStr = Field(unique=True, index=True, max_length=255)
    is_active: bool = True
    # Stored as VARCHAR(20) + CHECK constraint ck_user_role (see migration).
    # native_enum=False: no Postgres enum type, but values load as UserRole.
    role: UserRole = Field(
        default=UserRole.member,
        sa_type=sa.Enum(
            UserRole,
            native_enum=False,
            length=20,
            values_callable=lambda roles: [r.value for r in roles],
        ),
        sa_column_kwargs={"server_default": UserRole.member.value},
    )
    full_name: str | None = Field(default=None, max_length=255)


# Properties to receive via API on creation
class UserCreate(UserBase):
    password: str = Field(min_length=8, max_length=128)


class UserRegister(SQLModel):
    email: EmailStr = Field(max_length=255)
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, max_length=255)


# Properties to receive via API on update, all are optional
class UserUpdate(SQLModel):
    email: EmailStr | None = Field(default=None, max_length=255)
    is_active: bool | None = None
    role: UserRole | None = None
    full_name: str | None = Field(default=None, max_length=255)
    password: str | None = Field(default=None, min_length=8, max_length=128)


# Optimistic locking of user edits, in two groups that change independently:
# - access_version: role and is_active. Only admin edits of those bump it.
# - profile_version: email, full_name and password. Every write of those bumps
#   it, so a user's own edits never make an admin's revocation fail.
ACCESS_FIELDS = frozenset({"role", "is_active"})
PROFILE_FIELDS = frozenset({"email", "full_name", "password"})
# Postgres INTEGER. A larger expected version is a 422, not a database error.
MAX_VERSION = 2**31 - 1


def _require_version(
    model: SQLModel, fields: frozenset[str], expected: int | None, name: str
) -> None:
    sent = sorted(model.model_fields_set & fields)
    if sent and expected is None:
        raise ValueError(f"{name} is required when sending {', '.join(sent)}")


# Admin PATCH /users/{id}. Each expected version is the one the edit form was
# loaded from, required only when a field of its group is sent.
class UserAdminUpdate(UserUpdate):
    expected_access_version: int | None = Field(default=None, ge=1, le=MAX_VERSION)
    expected_profile_version: int | None = Field(default=None, ge=1, le=MAX_VERSION)

    @model_validator(mode="after")
    def _require_expected_versions(self) -> Self:
        _require_version(
            self, ACCESS_FIELDS, self.expected_access_version, "expected_access_version"
        )
        _require_version(
            self,
            PROFILE_FIELDS,
            self.expected_profile_version,
            "expected_profile_version",
        )
        return self


class UserUpdateMe(SQLModel):
    full_name: str | None = Field(default=None, max_length=255)
    email: EmailStr | None = Field(default=None, max_length=255)
    expected_profile_version: int | None = Field(default=None, ge=1, le=MAX_VERSION)

    @model_validator(mode="after")
    def _require_expected_version(self) -> Self:
        _require_version(
            self,
            PROFILE_FIELDS,
            self.expected_profile_version,
            "expected_profile_version",
        )
        return self


class UpdatePassword(SQLModel):
    current_password: str = Field(min_length=8, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


# Database model, database table inferred from class name
class User(UserBase, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    hashed_password: str
    created_at: datetime | None = Field(default_factory=get_datetime_utc)
    # Optimistic locks, see ACCESS_FIELDS and PROFILE_FIELDS.
    access_version: int = Field(default=1, sa_column_kwargs={"server_default": "1"})
    profile_version: int = Field(default=1, sa_column_kwargs={"server_default": "1"})
    items: list[Item] = Relationship(back_populates="owner", cascade_delete=True)


# Properties to return via API, id is always required
class UserPublic(UserBase):
    id: uuid.UUID
    created_at: datetime | None = None
    access_version: int
    profile_version: int


class UsersPublic(SQLModel):
    data: list[UserPublic]
    count: int


# Shared properties
class ItemBase(SQLModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=255)


# Properties to receive on item creation
class ItemCreate(ItemBase):
    pass


# Properties to receive on item update
class ItemUpdate(SQLModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=255)


# Database model, database table inferred from class name
class Item(ItemBase, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    created_at: datetime | None = Field(default_factory=get_datetime_utc)
    owner_id: uuid.UUID = Field(
        foreign_key="user.id", nullable=False, ondelete="CASCADE"
    )
    owner: User | None = Relationship(back_populates="items")


# Properties to return via API, id is always required
class ItemPublic(ItemBase):
    id: uuid.UUID
    owner_id: uuid.UUID
    created_at: datetime | None = None


class ItemsPublic(SQLModel):
    data: list[ItemPublic]
    count: int


class Metrics(SQLModel):
    total_users: int
    active_users: int
    users_by_role: dict[str, int]


# Generic message
class Message(SQLModel):
    message: str


# JSON payload containing access token
class Token(SQLModel):
    access_token: str
    token_type: str = "bearer"


# Contents of JWT token
class TokenPayload(SQLModel):
    sub: str | None = None


class NewPassword(SQLModel):
    token: str
    new_password: str = Field(min_length=8, max_length=128)
