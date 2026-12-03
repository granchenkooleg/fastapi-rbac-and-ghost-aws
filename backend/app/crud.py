import uuid
from collections.abc import Iterable
from typing import Any

import sqlalchemy as sa
from sqlmodel import Session, col, select

from app.core.security import get_password_hash, verify_password
from app.models import Item, ItemCreate, User, UserCreate

# The user columns each version protects (password is stored as hashed_password).
ACCESS_COLUMNS = frozenset({"role", "is_active"})
PROFILE_COLUMNS = frozenset({"email", "full_name", "hashed_password"})


def create_user(*, session: Session, user_create: UserCreate) -> User:
    db_obj = User.model_validate(
        user_create, update={"hashed_password": get_password_hash(user_create.password)}
    )
    session.add(db_obj)
    session.commit()
    session.refresh(db_obj)
    return db_obj


def update_user_columns(
    *,
    session: Session,
    user_id: uuid.UUID,
    values: dict[str, Any],
    expected_access_version: int | None = None,
    expected_profile_version: int | None = None,
    only_if: Iterable[Any] = (),
    bump_versions: bool = True,
) -> bool:
    """Write `values` to one user in a single UPDATE, so the checks and the
    write are atomic (compare-and-set).

    For each version group that `values` touches, the row must still be at the
    expected version, if one is given, and that version is bumped unless
    `bump_versions` is False. `only_if` adds more conditions. Returns False if
    no row matched: then nothing was written and the session is rolled back.
    Every write of these columns must go through here.
    """
    unknown = values.keys() - ACCESS_COLUMNS - PROFILE_COLUMNS
    if unknown:
        raise ValueError(f"Not a versioned user column: {sorted(unknown)}")
    conditions = [col(User.id) == user_id, *only_if]
    bumps: dict[str, Any] = {}
    if values.keys() & ACCESS_COLUMNS:
        if expected_access_version is not None:
            conditions.append(col(User.access_version) == expected_access_version)
        if bump_versions:
            bumps["access_version"] = col(User.access_version) + 1
    if values.keys() & PROFILE_COLUMNS:
        if expected_profile_version is not None:
            conditions.append(col(User.profile_version) == expected_profile_version)
        if bump_versions:
            bumps["profile_version"] = col(User.profile_version) + 1

    result = session.exec(sa.update(User).where(*conditions).values(**values, **bumps))
    if result.rowcount == 0:
        session.rollback()
        return False
    session.commit()
    return True


def get_user_by_email(*, session: Session, email: str) -> User | None:
    statement = select(User).where(User.email == email)
    session_user = session.exec(statement).first()
    return session_user


# Dummy hash to use for timing attack prevention when user is not found
# This is an Argon2 hash of a random password, used to ensure constant-time comparison
DUMMY_HASH = "$argon2id$v=19$m=65536,t=3,p=4$MjQyZWE1MzBjYjJlZTI0Yw$YTU4NGM5ZTZmYjE2NzZlZjY0ZWY3ZGRkY2U2OWFjNjk"


def authenticate(*, session: Session, email: str, password: str) -> User | None:
    db_user = get_user_by_email(session=session, email=email)
    if not db_user:
        # Prevent timing attacks by running password verification even when user doesn't exist
        # This ensures the response time is similar whether or not the email exists
        verify_password(password, DUMMY_HASH)
        return None
    checked_hash = db_user.hashed_password
    verified, updated_password_hash = verify_password(password, checked_hash)
    if not verified:
        return None
    if updated_password_hash:
        # Same password, new hash: no version bump, so open forms stay valid.
        # Replace only the hash that was checked: if the password changed
        # meanwhile, skip the rehash rather than restore the old password.
        update_user_columns(
            session=session,
            user_id=db_user.id,
            values={"hashed_password": updated_password_hash},
            only_if=[col(User.hashed_password) == checked_hash],
            bump_versions=False,
        )
        session.refresh(db_user)
    return db_user


def create_item(*, session: Session, item_in: ItemCreate, owner_id: uuid.UUID) -> Item:
    db_item = Item.model_validate(item_in, update={"owner_id": owner_id})
    session.add(db_item)
    session.commit()
    session.refresh(db_item)
    return db_item
