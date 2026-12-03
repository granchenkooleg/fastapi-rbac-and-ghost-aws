"""Concurrent edits of a user. Rule: a save made from an older version of a
user never overwrites a newer one.

Two version counters:
- access_version: role and is_active. Only admin edits of those fields check
  and bump it, so a user's own edits can't block a revocation.
- profile_version: email, full_name and password. Every write path that
  changes them compares and bumps it (admin edit, /me, /me/password) or bumps
  it (reset-password).
"""

import threading
from collections.abc import Callable
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from pwdlib.hashers.bcrypt import BcryptHasher
from sqlmodel import Session

import app.api.routes.users as users_routes
from app import crud
from app.core.config import settings
from app.core.db import engine
from app.core.security import get_password_hash, verify_password
from app.models import User, UserCreate, UserRole
from app.utils import generate_password_reset_token
from tests.utils.user import user_authentication_headers
from tests.utils.utils import random_email, random_lower_string

API = settings.API_V1_STR
CONFLICT = "This user was changed by someone else. Reload."
MAX_VERSION = 2**31 - 1


def _new_user(
    client: TestClient, db: Session, role: UserRole = UserRole.member
) -> tuple[User, dict[str, str], str]:
    """A fresh user, their auth headers and their password."""
    email = random_email()
    password = random_lower_string()
    user = crud.create_user(
        session=db, user_create=UserCreate(email=email, password=password, role=role)
    )
    headers = user_authentication_headers(client=client, email=email, password=password)
    db.refresh(user)
    return user, headers, password


def _versions(db: Session, user: User) -> tuple[int, int]:
    db.refresh(user)
    return user.access_version, user.profile_version


def _admin_patch(
    client: TestClient, headers: dict[str, str], user: User, **body: Any
) -> Any:
    return client.patch(f"{API}/users/{user.id}", headers=headers, json=body)


def _commit_elsewhere(user: User, **values: Any) -> None:
    """Another request's write, committed in its own session and transaction."""
    with Session(engine) as other:
        other.exec(sa.update(User).where(User.id == user.id).values(**values))
        other.commit()


# --- Admin PATCH /users/{id}: access fields --------------------------------


def test_stale_access_edit_is_rejected(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    user, _, _ = _new_user(client, db, UserRole.manager)
    access, profile = _versions(db, user)

    # Two admins opened the form. The first revokes access.
    r = _admin_patch(
        client,
        superuser_token_headers,
        user,
        role="member",
        is_active=False,
        expected_access_version=access,
    )
    assert r.status_code == 200
    assert r.json()["access_version"] == access + 1
    assert r.json()["profile_version"] == profile

    # The second, stale form would restore the role and is_active.
    r = _admin_patch(
        client,
        superuser_token_headers,
        user,
        role="manager",
        is_active=True,
        expected_access_version=access,
    )
    assert r.status_code == 409
    assert r.json()["detail"] == CONFLICT

    db.refresh(user)
    assert user.role == UserRole.member
    assert user.is_active is False
    assert _versions(db, user) == (access + 1, profile)


def test_self_profile_edits_do_not_block_revocation(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    """A member who keeps editing their own profile can't make the admin's
    demotion or deactivation fail (was F4)."""
    user, headers, _ = _new_user(client, db, UserRole.manager)
    access, profile = _versions(db, user)  # admin opens the form here

    for i in range(3):
        r = client.patch(
            f"{API}/users/me",
            headers=headers,
            json={"full_name": f"spam {i}", "expected_profile_version": profile + i},
        )
        assert r.status_code == 200

    r = _admin_patch(
        client,
        superuser_token_headers,
        user,
        role="member",
        is_active=False,
        expected_access_version=access,
    )
    assert r.status_code == 200
    db.refresh(user)
    assert user.role == UserRole.member
    assert user.is_active is False
    assert user.full_name == "spam 2"
    assert _versions(db, user) == (access + 1, profile + 3)


def test_concurrent_access_edit_waits_on_row_lock_then_409(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    user, _, _ = _new_user(client, db, UserRole.manager)
    access, _ = _versions(db, user)
    result: dict[str, Any] = {}

    with Session(engine) as other:
        # Admin A's compare-and-set holds the row lock, not yet committed.
        other.exec(
            sa.update(User)
            .where(User.id == user.id, User.access_version == access)
            .values(role=UserRole.member, access_version=User.access_version + 1)
        )
        t = threading.Thread(
            target=lambda: result.setdefault(
                "r",
                _admin_patch(
                    client,
                    superuser_token_headers,
                    user,
                    role="admin",
                    expected_access_version=access,
                ),
            )
        )
        t.start()
        t.join(1.0)
        assert t.is_alive(), "admin B did not wait for the row lock"
        other.commit()
    t.join(10)

    assert result["r"].status_code == 409
    db.refresh(user)
    assert user.role == UserRole.member
    assert user.access_version == access + 1


# --- Admin PATCH /users/{id}: profile fields -------------------------------


def test_stale_profile_edit_is_rejected(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    user, headers, _ = _new_user(client, db)
    access, profile = _versions(db, user)  # admin opens the form here

    r = client.patch(
        f"{API}/users/me",
        headers=headers,
        json={"full_name": "Self", "expected_profile_version": profile},
    )
    assert r.status_code == 200

    r = _admin_patch(
        client,
        superuser_token_headers,
        user,
        full_name="Admin",
        expected_profile_version=profile,
    )
    assert r.status_code == 409
    assert r.json()["detail"] == CONFLICT
    db.refresh(user)
    assert user.full_name == "Self"
    assert _versions(db, user) == (access, profile + 1)


def test_stale_admin_password_is_rejected(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    user, _, _ = _new_user(client, db)
    access, profile = _versions(db, user)
    r = _admin_patch(
        client,
        superuser_token_headers,
        user,
        full_name="A",
        expected_profile_version=profile,
    )
    assert r.status_code == 200
    db.refresh(user)
    before = user.hashed_password

    r = _admin_patch(
        client,
        superuser_token_headers,
        user,
        password="stale-pass-123",
        expected_profile_version=profile,
    )
    assert r.status_code == 409
    db.refresh(user)
    assert user.hashed_password == before
    assert _versions(db, user) == (access, profile + 1)


def test_mixed_edit_is_rejected_when_one_group_is_stale(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    user, headers, _ = _new_user(client, db, UserRole.manager)
    access, profile = _versions(db, user)

    r = client.patch(
        f"{API}/users/me",
        headers=headers,
        json={"full_name": "Self", "expected_profile_version": profile},
    )
    assert r.status_code == 200

    # Access is current, profile is stale: nothing is written, role included.
    r = _admin_patch(
        client,
        superuser_token_headers,
        user,
        role="member",
        full_name="Admin",
        expected_access_version=access,
        expected_profile_version=profile,
    )
    assert r.status_code == 409
    db.refresh(user)
    assert user.role == UserRole.manager
    assert user.full_name == "Self"
    assert _versions(db, user) == (access, profile + 1)


def test_mixed_edit_bumps_both_versions(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    user, _, _ = _new_user(client, db, UserRole.manager)
    access, profile = _versions(db, user)

    r = _admin_patch(
        client,
        superuser_token_headers,
        user,
        role="member",
        full_name="Both",
        expected_access_version=access,
        expected_profile_version=profile,
    )
    assert r.status_code == 200
    assert r.json()["access_version"] == access + 1
    assert r.json()["profile_version"] == profile + 1
    db.refresh(user)
    assert user.role == UserRole.member
    assert user.full_name == "Both"


def test_admin_edit_with_no_fields_changes_nothing(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    user, _, _ = _new_user(client, db)
    access, profile = _versions(db, user)
    r = _admin_patch(
        client,
        superuser_token_headers,
        user,
        expected_access_version=access,
        expected_profile_version=profile,
    )
    assert r.status_code == 200
    assert _versions(db, user) == (access, profile)


# --- Admin PATCH /users/{id}: validation -----------------------------------


@pytest.mark.parametrize(
    "body",
    [
        {"role": "member"},
        {"is_active": False},
        {"role": "member", "expected_profile_version": 1},
        {"email": "x@example.com"},
        {"full_name": "x"},
        {"password": "new-pass-123"},
        {"full_name": "x", "expected_access_version": 1},
        # The old single-version field is not accepted in place of either.
        {"is_active": False, "expected_version": 1},
    ],
)
def test_missing_expected_version_is_422(
    client: TestClient,
    superuser_token_headers: dict[str, str],
    db: Session,
    body: dict[str, Any],
) -> None:
    user, _, _ = _new_user(client, db)
    before = _versions(db, user)
    r = _admin_patch(client, superuser_token_headers, user, **body)
    assert r.status_code == 422
    db.refresh(user)
    assert user.is_active is True
    assert user.role == UserRole.member
    assert _versions(db, user) == before


@pytest.mark.parametrize(
    "field", ["expected_access_version", "expected_profile_version"]
)
@pytest.mark.parametrize("bad", [0, -1, None, "x", 1.5, MAX_VERSION + 1, 2**63, 10**30])
def test_out_of_range_expected_version_is_422(
    client: TestClient,
    superuser_token_headers: dict[str, str],
    db: Session,
    field: str,
    bad: Any,
) -> None:
    """Includes values past Postgres INTEGER, which used to be a 500 (was F5)."""
    user, _, _ = _new_user(client, db)
    body = {"is_active": False, "full_name": "x"}
    body["expected_access_version"] = user.access_version
    body["expected_profile_version"] = user.profile_version
    body[field] = bad
    r = _admin_patch(client, superuser_token_headers, user, **body)
    assert r.status_code == 422
    db.refresh(user)
    assert user.is_active is True


def test_max_expected_version_is_a_conflict_not_an_error(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    user, _, _ = _new_user(client, db)
    r = _admin_patch(
        client,
        superuser_token_headers,
        user,
        is_active=False,
        expected_access_version=MAX_VERSION,
    )
    assert r.status_code == 409


# --- PATCH /users/me -------------------------------------------------------


def test_me_with_current_version_bumps_profile_only(
    client: TestClient, db: Session
) -> None:
    user, headers, _ = _new_user(client, db)
    access, profile = _versions(db, user)
    r = client.patch(
        f"{API}/users/me",
        headers=headers,
        json={"full_name": "Self", "expected_profile_version": profile},
    )
    assert r.status_code == 200
    assert r.json()["full_name"] == "Self"
    assert r.json()["profile_version"] == profile + 1
    assert _versions(db, user) == (access, profile + 1)


def test_stale_me_edit_cannot_overwrite_admin_email(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    """The user's Settings form was opened before an admin changed their email
    (was F3)."""
    user, headers, _ = _new_user(client, db)
    old_email = user.email
    access, profile = _versions(db, user)

    new_email = random_email()
    r = _admin_patch(
        client,
        superuser_token_headers,
        user,
        email=new_email,
        expected_profile_version=profile,
    )
    assert r.status_code == 200

    r = client.patch(
        f"{API}/users/me",
        headers=headers,
        json={"email": old_email, "expected_profile_version": profile},
    )
    assert r.status_code == 409
    assert r.json()["detail"] == CONFLICT
    db.refresh(user)
    assert user.email == new_email
    assert _versions(db, user) == (access, profile + 1)


@pytest.mark.parametrize(
    "body",
    [
        {"full_name": "x"},
        {"email": "x@example.com"},
        {"full_name": "x", "expected_profile_version": 0},
        {"full_name": "x", "expected_profile_version": MAX_VERSION + 1},
        {"full_name": "x", "expected_version": 1},
    ],
)
def test_me_without_valid_expected_profile_version_is_422(
    client: TestClient, db: Session, body: dict[str, Any]
) -> None:
    user, headers, _ = _new_user(client, db)
    before = _versions(db, user)
    r = client.patch(f"{API}/users/me", headers=headers, json=body)
    assert r.status_code == 422
    db.refresh(user)
    assert user.full_name is None
    assert _versions(db, user) == before


@pytest.mark.parametrize("body", [{}, {"expected_profile_version": 1}])
def test_empty_me_edit_changes_nothing(
    client: TestClient, db: Session, body: dict[str, Any]
) -> None:
    user, headers, _ = _new_user(client, db)
    before = _versions(db, user)
    r = client.patch(f"{API}/users/me", headers=headers, json=body)
    assert r.status_code == 200
    assert _versions(db, user) == before


def test_me_edit_racing_deactivation_keeps_is_active_false(
    client: TestClient, db: Session
) -> None:
    """/me writes only profile columns, so it can't restore is_active."""
    user, headers, _ = _new_user(client, db)
    _, profile = _versions(db, user)
    real_lookup = users_routes.crud.get_user_by_email

    def deactivate_then_lookup(*, session: Session, email: str) -> User | None:
        _commit_elsewhere(user, is_active=False, access_version=User.access_version + 1)
        return real_lookup(session=session, email=email)

    mp = pytest.MonkeyPatch()
    mp.setattr(users_routes.crud, "get_user_by_email", deactivate_then_lookup)
    try:
        r = client.patch(
            f"{API}/users/me",
            headers=headers,
            json={"email": random_email(), "expected_profile_version": profile},
        )
    finally:
        mp.undo()
    assert r.status_code == 200
    db.refresh(user)
    assert user.is_active is False


# --- PATCH /users/me/password ----------------------------------------------


def test_own_password_change_makes_admin_form_stale(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    """Was F1."""
    user, headers, password = _new_user(client, db)
    access, profile = _versions(db, user)  # admin opens the form here

    r = client.patch(
        f"{API}/users/me/password",
        headers=headers,
        json={"current_password": password, "new_password": "user-new-pass-1"},
    )
    assert r.status_code == 200
    assert _versions(db, user) == (access, profile + 1)
    after_user = user.hashed_password

    r = _admin_patch(
        client,
        superuser_token_headers,
        user,
        password="admin-old-form-pw",
        expected_profile_version=profile,
    )
    assert r.status_code == 409
    db.refresh(user)
    assert user.hashed_password == after_user


def test_own_password_change_cannot_overwrite_admin_reset(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An admin resets a compromised account's password while the attacker, who
    knows the old password, calls /me/password. The attacker's request checked
    the old hash, so it must not win (was F2)."""
    user, headers, old_password = _new_user(client, db)
    admin_hash = get_password_hash("admin-reset-pw-1")
    real_verify = users_routes.verify_password

    def verify_then_admin_commits(plain: str, hashed: str) -> tuple[bool, str | None]:
        # The admin's save lands between this request's load and its write.
        _commit_elsewhere(
            user, hashed_password=admin_hash, profile_version=User.profile_version + 1
        )
        return real_verify(plain, hashed)

    monkeypatch.setattr(users_routes, "verify_password", verify_then_admin_commits)
    r = client.patch(
        f"{API}/users/me/password",
        headers=headers,
        json={"current_password": old_password, "new_password": "attacker-pw-1"},
    )
    assert r.status_code == 409
    db.refresh(user)
    assert user.hashed_password == admin_hash


# --- POST /reset-password/ -------------------------------------------------


def test_reset_password_bumps_profile_version(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    """Was F1b. A reset doesn't check a version (the token is the proof), but
    it bumps profile_version so forms opened before it become stale."""
    user, _, _ = _new_user(client, db)
    access, profile = _versions(db, user)

    r = client.post(
        f"{API}/reset-password/",
        json={
            "token": generate_password_reset_token(email=user.email),
            "new_password": "reset-pass-123",
        },
    )
    assert r.status_code == 200
    assert _versions(db, user) == (access, profile + 1)
    reset_hash = user.hashed_password

    r = _admin_patch(
        client,
        superuser_token_headers,
        user,
        password="admin-old-form-pw",
        expected_profile_version=profile,
    )
    assert r.status_code == 409
    db.refresh(user)
    assert user.hashed_password == reset_hash


# --- Login: transparent rehash of a legacy hash ----------------------------


def _bcrypt_user(db: Session) -> tuple[User, str]:
    email = random_email()
    password = random_lower_string()
    user = User(
        email=email, hashed_password=BcryptHasher().hash(password), is_active=True
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user, password


def _login(client: TestClient, email: str, password: str) -> Any:
    return client.post(
        f"{API}/login/access-token", data={"username": email, "password": password}
    )


def test_login_rehash_does_not_bump_profile_version(
    client: TestClient, db: Session
) -> None:
    """Same password, new hash: forms opened before the login stay valid."""
    user, password = _bcrypt_user(db)
    before = _versions(db, user)
    assert _login(client, user.email, password).status_code == 200
    db.refresh(user)
    assert user.hashed_password.startswith("$argon2")
    assert _versions(db, user) == before


def test_login_rehash_cannot_overwrite_admin_reset(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Login with the old password rehashes the hash it checked. If an admin
    reset lands in between, the rehash must not restore the old password (was
    F6). The login itself was valid when checked, so it still succeeds."""
    user, old_password = _bcrypt_user(db)
    admin_hash = get_password_hash("admin-reset-pw-1")
    real_verify: Callable[[str, str], tuple[bool, str | None]] = verify_password

    def verify_then_admin_commits(plain: str, hashed: str) -> tuple[bool, str | None]:
        _commit_elsewhere(
            user, hashed_password=admin_hash, profile_version=User.profile_version + 1
        )
        return real_verify(plain, hashed)

    monkeypatch.setattr(crud, "verify_password", verify_then_admin_commits)
    assert _login(client, user.email, old_password).status_code == 200
    db.refresh(user)
    assert user.hashed_password == admin_hash
