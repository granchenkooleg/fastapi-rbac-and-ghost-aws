"""Optimistic locking on the admin PATCH /users/{id}: a save made from an older
version of a user never overwrites a newer one."""

from fastapi.testclient import TestClient
from sqlmodel import Session

from app import crud
from app.core.config import settings
from app.models import UserCreate, UserRole
from tests.utils.user import create_user_with_token
from tests.utils.utils import random_email, random_lower_string

API = settings.API_V1_STR
CONFLICT = "This user was changed by someone else. Reload."


def test_stale_admin_patch_is_rejected(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    user = crud.create_user(
        session=db,
        user_create=UserCreate(
            email=random_email(),
            password=random_lower_string(),
            role=UserRole.manager,
        ),
    )
    assert user.version == 1

    # Two admins opened the edit form at version 1. The first revokes access.
    r = client.patch(
        f"{API}/users/{user.id}",
        headers=superuser_token_headers,
        json={"role": "member", "is_active": False, "expected_version": 1},
    )
    assert r.status_code == 200
    assert r.json()["role"] == "member"
    assert r.json()["is_active"] is False
    assert r.json()["version"] == 2

    # The second, stale form would restore the revoked role and is_active.
    r = client.patch(
        f"{API}/users/{user.id}",
        headers=superuser_token_headers,
        json={"role": "manager", "is_active": True, "expected_version": 1},
    )
    assert r.status_code == 409
    assert r.json()["detail"] == CONFLICT

    db.refresh(user)
    assert user.role == UserRole.member
    assert user.is_active is False
    assert user.version == 2


def test_patch_with_current_version_succeeds(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    user = crud.create_user(
        session=db,
        user_create=UserCreate(email=random_email(), password=random_lower_string()),
    )
    r = client.get(f"{API}/users/{user.id}", headers=superuser_token_headers)
    assert r.status_code == 200
    version = r.json()["version"]

    r = client.patch(
        f"{API}/users/{user.id}",
        headers=superuser_token_headers,
        json={"full_name": "New Name", "expected_version": version},
    )
    assert r.status_code == 200
    assert r.json()["full_name"] == "New Name"
    assert r.json()["version"] == version + 1

    db.refresh(user)
    assert user.full_name == "New Name"
    assert user.role == UserRole.member
    assert user.is_active is True
    assert user.version == version + 1


def test_patch_without_expected_version_is_422(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    user = crud.create_user(
        session=db,
        user_create=UserCreate(email=random_email(), password=random_lower_string()),
    )
    r = client.patch(
        f"{API}/users/{user.id}",
        headers=superuser_token_headers,
        json={"is_active": False},
    )
    assert r.status_code == 422
    db.refresh(user)
    assert user.is_active is True
    assert user.version == 1


def test_update_me_bumps_version(client: TestClient, db: Session) -> None:
    """A self-edit makes an admin form opened before it stale."""
    user, headers = create_user_with_token(client=client, db=db, role=UserRole.member)
    assert user.version == 1

    r = client.patch(f"{API}/users/me", headers=headers, json={"full_name": "Self"})
    assert r.status_code == 200
    assert r.json()["version"] == 2

    db.refresh(user)
    assert user.version == 2
