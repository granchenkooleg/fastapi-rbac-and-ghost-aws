"""Security-critical role checks: Admin / Manager / Member and live sessions."""

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app import crud
from app.core.config import settings
from app.models import User, UserRole
from tests.utils.user import create_random_user, create_user_with_token
from tests.utils.utils import random_email, random_lower_string

API = settings.API_V1_STR
Auth = tuple[User, dict[str, str]]


# Function-scoped: several tests demote, deactivate or delete these users.
@pytest.fixture
def manager(client: TestClient, db: Session) -> Auth:
    return create_user_with_token(client=client, db=db, role=UserRole.manager)


@pytest.fixture
def member(client: TestClient, db: Session) -> Auth:
    return create_user_with_token(client=client, db=db, role=UserRole.member)


# --- Live sessions: changes apply to already-issued tokens ---


def test_demotion_applies_to_existing_token(
    client: TestClient, superuser_token_headers: dict[str, str], manager: Auth
) -> None:
    user, headers = manager
    assert client.get(f"{API}/users/", headers=headers).status_code == 200

    r = client.patch(
        f"{API}/users/{user.id}",
        headers=superuser_token_headers,
        json={"role": "member", "expected_access_version": user.access_version},
    )
    assert r.status_code == 200

    # Same token, no re-login: role is re-read from the DB on every request.
    assert client.get(f"{API}/users/", headers=headers).status_code == 403
    me = client.get(f"{API}/users/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["role"] == "member"


def test_deactivation_applies_to_existing_token(
    client: TestClient, superuser_token_headers: dict[str, str], member: Auth
) -> None:
    user, headers = member
    assert client.get(f"{API}/users/me", headers=headers).status_code == 200

    r = client.patch(
        f"{API}/users/{user.id}",
        headers=superuser_token_headers,
        json={"is_active": False, "expected_access_version": user.access_version},
    )
    assert r.status_code == 200

    r = client.get(f"{API}/users/me", headers=headers)
    assert r.status_code == 401
    assert r.json()["detail"] == "Inactive user"
    assert r.headers["WWW-Authenticate"] == "Bearer"


def test_deleted_user_token_is_401(
    client: TestClient, superuser_token_headers: dict[str, str], member: Auth
) -> None:
    user, headers = member
    r = client.delete(f"{API}/users/{user.id}", headers=superuser_token_headers)
    assert r.status_code == 200

    r = client.get(f"{API}/users/me", headers=headers)
    assert r.status_code == 401
    assert r.json()["detail"] == "User not found"


def test_bad_or_missing_token_is_401(client: TestClient) -> None:
    r = client.get(f"{API}/users/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert r.status_code == 401
    assert r.json()["detail"] == "Could not validate credentials"
    assert r.headers["WWW-Authenticate"] == "Bearer"

    assert client.get(f"{API}/users/me").status_code == 401


# --- Manager: read users and metrics, never change access ---


def test_manager_can_read_users_and_metrics(
    client: TestClient, db: Session, manager: Auth
) -> None:
    _, headers = manager
    other = create_random_user(db)

    assert client.get(f"{API}/users/", headers=headers).status_code == 200
    r = client.get(f"{API}/users/{other.id}", headers=headers)
    assert r.status_code == 200
    assert r.json()["email"] == other.email

    r = client.get(f"{API}/metrics/", headers=headers)
    assert r.status_code == 200
    metrics = r.json()
    assert set(metrics["users_by_role"]) == {"admin", "manager", "member"}
    assert metrics["users_by_role"]["admin"] >= 1
    assert metrics["users_by_role"]["manager"] >= 1
    assert metrics["total_users"] == sum(metrics["users_by_role"].values())


def test_manager_cannot_create_update_or_delete_users(
    client: TestClient, db: Session, manager: Auth, member: Auth
) -> None:
    _, headers = manager
    target, _ = member

    r = client.post(
        f"{API}/users/",
        headers=headers,
        json={"email": random_email(), "password": random_lower_string()},
    )
    assert r.status_code == 403
    for body in ({"role": "admin"}, {"is_active": False}, {"full_name": "x"}):
        json = {
            **body,
            "expected_access_version": target.access_version,
            "expected_profile_version": target.profile_version,
        }
        r = client.patch(f"{API}/users/{target.id}", headers=headers, json=json)
        assert r.status_code == 403
    assert client.delete(f"{API}/users/{target.id}", headers=headers).status_code == 403

    db.refresh(target)
    assert target.role == UserRole.member
    assert target.is_active is True
    assert target.full_name is None


def test_manager_sees_only_own_items_admin_sees_all(
    client: TestClient, superuser_token_headers: dict[str, str], manager: Auth
) -> None:
    _, headers = manager
    r = client.post(
        f"{API}/items/", headers=superuser_token_headers, json={"title": "admin item"}
    )
    assert r.status_code == 200
    admin_item_id = r.json()["id"]

    # Manager role grants user/metrics read access, not access to others' items.
    r = client.get(f"{API}/items/?limit=10000", headers=headers)
    assert r.status_code == 200
    assert admin_item_id not in {item["id"] for item in r.json()["data"]}
    assert (
        client.get(f"{API}/items/{admin_item_id}", headers=headers).status_code == 403
    )

    # Admin keeps the old superuser behaviour: sees everyone's items.
    r = client.post(f"{API}/items/", headers=headers, json={"title": "manager item"})
    assert r.status_code == 200
    manager_item_id = r.json()["id"]
    r = client.get(f"{API}/items/?limit=10000", headers=superuser_token_headers)
    assert r.status_code == 200
    assert manager_item_id in {item["id"] for item in r.json()["data"]}


def test_manager_cannot_raise_own_role(
    client: TestClient, db: Session, manager: Auth
) -> None:
    user, headers = manager
    r = client.patch(
        f"{API}/users/{user.id}",
        headers=headers,
        json={"role": "admin", "expected_access_version": user.access_version},
    )
    assert r.status_code == 403
    db.refresh(user)
    assert user.role == UserRole.manager


# --- Member: own profile only ---


def test_member_cannot_read_users_or_metrics(
    client: TestClient, db: Session, member: Auth
) -> None:
    _, headers = member
    other = create_random_user(db)

    assert client.get(f"{API}/users/", headers=headers).status_code == 403
    assert client.get(f"{API}/users/{other.id}", headers=headers).status_code == 403
    assert client.get(f"{API}/metrics/", headers=headers).status_code == 403


def test_member_cannot_raise_own_role(
    client: TestClient, db: Session, member: Auth
) -> None:
    user, headers = member

    # /users/me accepts only name/email; an extra "role" field is ignored.
    r = client.patch(
        f"{API}/users/me",
        headers=headers,
        json={
            "role": "admin",
            "full_name": "Me",
            "expected_profile_version": user.profile_version,
        },
    )
    assert r.status_code == 200
    assert r.json()["role"] == "member"
    assert r.json()["full_name"] == "Me"

    # The admin endpoint is closed to members, including for themselves.
    db.refresh(user)
    r = client.patch(
        f"{API}/users/{user.id}",
        headers=headers,
        json={"role": "admin", "expected_access_version": user.access_version},
    )
    assert r.status_code == 403

    db.refresh(user)
    assert user.role == UserRole.member


def test_signup_always_creates_member(client: TestClient, db: Session) -> None:
    email = random_email()
    r = client.post(
        f"{API}/users/signup",
        json={"email": email, "password": random_lower_string(), "role": "admin"},
    )
    assert r.status_code == 200
    assert r.json()["role"] == "member"
    user = crud.get_user_by_email(session=db, email=email)
    assert user
    assert user.role == UserRole.member


# --- Admin: cannot lock themselves out ---


def test_admin_cannot_change_own_role_or_active_status(
    client: TestClient, db: Session, superuser_token_headers: dict[str, str]
) -> None:
    admin = crud.get_user_by_email(session=db, email=settings.FIRST_SUPERUSER)
    assert admin
    db.refresh(admin)  # the shared session may hold older versions

    for body in ({"role": "member"}, {"is_active": False}):
        json = {**body, "expected_access_version": admin.access_version}
        r = client.patch(
            f"{API}/users/{admin.id}", headers=superuser_token_headers, json=json
        )
        assert r.status_code == 403
        assert (
            r.json()["detail"] == "Admins cannot change their own role or active status"
        )

    db.refresh(admin)
    assert admin.role == UserRole.admin
    assert admin.is_active is True

    # Re-sending the current values (as the edit form does) is allowed.
    r = client.patch(
        f"{API}/users/{admin.id}",
        headers=superuser_token_headers,
        json={
            "role": "admin",
            "is_active": True,
            "full_name": admin.full_name,
            "expected_access_version": admin.access_version,
            "expected_profile_version": admin.profile_version,
        },
    )
    assert r.status_code == 200
