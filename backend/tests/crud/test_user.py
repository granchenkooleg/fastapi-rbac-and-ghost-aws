import pytest
from fastapi.encoders import jsonable_encoder
from pwdlib.hashers.bcrypt import BcryptHasher
from sqlmodel import Session, col

from app import crud
from app.core.security import get_password_hash, verify_password
from app.models import User, UserCreate, UserRole
from tests.utils.utils import random_email, random_lower_string


def test_create_user(db: Session) -> None:
    email = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=email, password=password)
    user = crud.create_user(session=db, user_create=user_in)
    assert user.email == email
    assert hasattr(user, "hashed_password")


def test_authenticate_user(db: Session) -> None:
    email = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=email, password=password)
    user = crud.create_user(session=db, user_create=user_in)
    authenticated_user = crud.authenticate(session=db, email=email, password=password)
    assert authenticated_user
    assert user.email == authenticated_user.email


def test_not_authenticate_user(db: Session) -> None:
    email = random_email()
    password = random_lower_string()
    user = crud.authenticate(session=db, email=email, password=password)
    assert user is None


def test_check_if_user_is_active(db: Session) -> None:
    email = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=email, password=password)
    user = crud.create_user(session=db, user_create=user_in)
    assert user.is_active is True


def test_check_if_user_is_active_inactive(db: Session) -> None:
    email = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=email, password=password, is_active=False)
    user = crud.create_user(session=db, user_create=user_in)
    assert user.is_active is False


def test_check_if_user_is_admin(db: Session) -> None:
    email = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=email, password=password, role=UserRole.admin)
    user = crud.create_user(session=db, user_create=user_in)
    assert user.role == UserRole.admin


def test_check_if_user_is_member_by_default(db: Session) -> None:
    username = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=username, password=password)
    user = crud.create_user(session=db, user_create=user_in)
    assert user.role == UserRole.member


def test_get_user(db: Session) -> None:
    password = random_lower_string()
    username = random_email()
    user_in = UserCreate(email=username, password=password, role=UserRole.admin)
    user = crud.create_user(session=db, user_create=user_in)
    user_2 = db.get(User, user.id)
    assert user_2
    assert user.email == user_2.email
    assert jsonable_encoder(user) == jsonable_encoder(user_2)


def _new_user(db: Session) -> User:
    user_in = UserCreate(email=random_email(), password=random_lower_string())
    return crud.create_user(session=db, user_create=user_in)


def test_update_user_columns_bumps_only_the_groups_written(db: Session) -> None:
    user = _new_user(db)
    new_password = random_lower_string()
    assert crud.update_user_columns(
        session=db,
        user_id=user.id,
        values={"hashed_password": get_password_hash(new_password)},
        expected_profile_version=1,
    )
    db.refresh(user)
    verified, _ = verify_password(new_password, user.hashed_password)
    assert verified
    assert (user.access_version, user.profile_version) == (1, 2)

    assert crud.update_user_columns(
        session=db,
        user_id=user.id,
        values={"role": UserRole.manager, "full_name": "Both"},
        expected_access_version=1,
        expected_profile_version=2,
    )
    db.refresh(user)
    assert user.role == UserRole.manager
    assert (user.access_version, user.profile_version) == (2, 3)


def test_update_user_columns_stale_version_writes_nothing(db: Session) -> None:
    user = _new_user(db)
    assert not crud.update_user_columns(
        session=db,
        user_id=user.id,
        values={"is_active": False, "full_name": "x"},
        expected_access_version=1,
        expected_profile_version=2,  # stale: the row is at 1
    )
    db.refresh(user)
    assert user.is_active is True
    assert user.full_name is None
    assert (user.access_version, user.profile_version) == (1, 1)


def test_update_user_columns_only_if_and_no_bump(db: Session) -> None:
    user = _new_user(db)
    old_hash = user.hashed_password
    new_hash = get_password_hash(random_lower_string())

    assert not crud.update_user_columns(
        session=db,
        user_id=user.id,
        values={"hashed_password": new_hash},
        only_if=[col(User.hashed_password) == "not-the-hash"],
        bump_versions=False,
    )
    db.refresh(user)
    assert user.hashed_password == old_hash

    assert crud.update_user_columns(
        session=db,
        user_id=user.id,
        values={"hashed_password": new_hash},
        only_if=[col(User.hashed_password) == old_hash],
        bump_versions=False,
    )
    db.refresh(user)
    assert user.hashed_password == new_hash
    assert user.profile_version == 1


def test_update_user_columns_rejects_unversioned_columns(db: Session) -> None:
    user = _new_user(db)
    with pytest.raises(ValueError, match="access_version"):
        crud.update_user_columns(
            session=db, user_id=user.id, values={"access_version": 99}
        )


def test_authenticate_user_with_bcrypt_upgrades_to_argon2(db: Session) -> None:
    """Test that a user with bcrypt password hash gets upgraded to argon2 on login."""
    email = random_email()
    password = random_lower_string()

    # Create a bcrypt hash directly (simulating legacy password)
    bcrypt_hasher = BcryptHasher()
    bcrypt_hash = bcrypt_hasher.hash(password)
    assert bcrypt_hash.startswith("$2")  # bcrypt hashes start with $2

    # Create user with bcrypt hash directly in the database
    user = User(email=email, hashed_password=bcrypt_hash)
    db.add(user)
    db.commit()
    db.refresh(user)

    # Verify the hash is bcrypt before authentication
    assert user.hashed_password.startswith("$2")

    # Authenticate - this should upgrade the hash to argon2
    authenticated_user = crud.authenticate(session=db, email=email, password=password)
    assert authenticated_user
    assert authenticated_user.email == email

    db.refresh(authenticated_user)

    # Verify the hash was upgraded to argon2
    assert authenticated_user.hashed_password.startswith("$argon2")

    verified, updated_hash = verify_password(
        password, authenticated_user.hashed_password
    )
    assert verified
    # Should not need another update since it's already argon2
    assert updated_hash is None
