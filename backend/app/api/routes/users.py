import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import col, delete, func, select

from app import crud
from app.api.deps import (
    CurrentUser,
    SessionDep,
    require_admin,
    require_admin_or_manager,
)
from app.core.config import settings
from app.core.security import get_password_hash, verify_password
from app.models import (
    Item,
    Message,
    UpdatePassword,
    User,
    UserAdminUpdate,
    UserCreate,
    UserPublic,
    UserRegister,
    UserRole,
    UsersPublic,
    UserUpdateMe,
)
from app.utils import generate_new_account_email, send_email

router = APIRouter(prefix="/users", tags=["users"])

VERSION_CONFLICT = "This user was changed by someone else. Reload."


@router.get(
    "/",
    dependencies=[Depends(require_admin_or_manager)],
    response_model=UsersPublic,
)
def read_users(session: SessionDep, skip: int = 0, limit: int = 100) -> Any:
    """
    Retrieve users.
    """

    count_statement = select(func.count()).select_from(User)
    count = session.exec(count_statement).one()

    statement = (
        select(User).order_by(col(User.created_at).desc()).offset(skip).limit(limit)
    )
    users = session.exec(statement).all()

    users_public = [UserPublic.model_validate(user) for user in users]
    return UsersPublic(data=users_public, count=count)


@router.post("/", dependencies=[Depends(require_admin)], response_model=UserPublic)
def create_user(*, session: SessionDep, user_in: UserCreate) -> Any:
    """
    Create new user.
    """
    user = crud.get_user_by_email(session=session, email=user_in.email)
    if user:
        raise HTTPException(
            status_code=400,
            detail="The user with this email already exists in the system.",
        )

    user = crud.create_user(session=session, user_create=user_in)
    if settings.emails_enabled and user_in.email:
        email_data = generate_new_account_email(
            email_to=user_in.email, username=user_in.email, password=user_in.password
        )
        send_email(
            email_to=user_in.email,
            subject=email_data.subject,
            html_content=email_data.html_content,
        )
    return user


@router.patch("/me", response_model=UserPublic)
def update_user_me(
    *, session: SessionDep, user_in: UserUpdateMe, current_user: CurrentUser
) -> Any:
    """
    Update own user.
    """

    if user_in.email:
        existing_user = crud.get_user_by_email(session=session, email=user_in.email)
        if existing_user and existing_user.id != current_user.id:
            raise HTTPException(
                status_code=409, detail="User with this email already exists"
            )
    values = user_in.model_dump(
        exclude_unset=True, exclude={"expected_profile_version"}
    )
    if not values:
        return current_user
    if not crud.update_user_columns(
        session=session,
        user_id=current_user.id,
        values=values,
        expected_profile_version=user_in.expected_profile_version,
    ):
        raise HTTPException(status_code=409, detail=VERSION_CONFLICT)
    session.refresh(current_user)
    return current_user


@router.patch("/me/password", response_model=Message)
def update_password_me(
    *, session: SessionDep, body: UpdatePassword, current_user: CurrentUser
) -> Any:
    """
    Update own password.

    The current password is checked against the user as loaded by this
    request; if the password or profile changed since, nothing is written and
    the response is 409.
    """
    loaded_profile_version = current_user.profile_version
    verified, _ = verify_password(body.current_password, current_user.hashed_password)
    if not verified:
        raise HTTPException(status_code=400, detail="Incorrect password")
    if body.current_password == body.new_password:
        raise HTTPException(
            status_code=400, detail="New password cannot be the same as the current one"
        )
    if not crud.update_user_columns(
        session=session,
        user_id=current_user.id,
        values={"hashed_password": get_password_hash(body.new_password)},
        expected_profile_version=loaded_profile_version,
    ):
        raise HTTPException(status_code=409, detail=VERSION_CONFLICT)
    return Message(message="Password updated successfully")


@router.get("/me", response_model=UserPublic)
def read_user_me(current_user: CurrentUser) -> Any:
    """
    Get current user.
    """
    return current_user


@router.delete("/me", response_model=Message)
def delete_user_me(session: SessionDep, current_user: CurrentUser) -> Any:
    """
    Delete own user.
    """
    if current_user.role == UserRole.admin:
        raise HTTPException(
            status_code=403, detail="Admins are not allowed to delete themselves"
        )
    session.delete(current_user)
    session.commit()
    return Message(message="User deleted successfully")


@router.post("/signup", response_model=UserPublic)
def register_user(session: SessionDep, user_in: UserRegister) -> Any:
    """
    Create new user without the need to be logged in.
    """
    user = crud.get_user_by_email(session=session, email=user_in.email)
    if user:
        raise HTTPException(
            status_code=400,
            detail="The user with this email already exists in the system",
        )
    user_create = UserCreate.model_validate(user_in)
    user = crud.create_user(session=session, user_create=user_create)
    return user


@router.get("/{user_id}", response_model=UserPublic)
def read_user_by_id(
    user_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Any:
    """
    Get a specific user by id.
    """
    user = session.get(User, user_id)
    if user == current_user:
        return user
    if current_user.role not in (UserRole.admin, UserRole.manager):
        raise HTTPException(
            status_code=403,
            detail="The user doesn't have enough privileges",
        )
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return user


@router.patch(
    "/{user_id}",
    dependencies=[Depends(require_admin)],
    response_model=UserPublic,
)
def update_user(
    *,
    session: SessionDep,
    current_user: CurrentUser,
    user_id: uuid.UUID,
    user_in: UserAdminUpdate,
) -> Any:
    """
    Update a user.

    `expected_access_version` (for role, is_active) and
    `expected_profile_version` (for email, full_name, password) are the
    versions the edit form was loaded from. Each is required, and checked, only
    when a field of its group is sent. If a checked group changed since, nothing
    is written and the response is 409.
    """

    db_user = session.get(User, user_id)
    if not db_user:
        raise HTTPException(
            status_code=404,
            detail="The user with this id does not exist in the system",
        )
    # An admin can't demote or deactivate themselves (prevents admin lockout).
    # Only an actual change is blocked, so re-sending the current values is fine.
    if db_user.id == current_user.id and (
        (user_in.role is not None and user_in.role != db_user.role)
        or (user_in.is_active is not None and user_in.is_active != db_user.is_active)
    ):
        raise HTTPException(
            status_code=403,
            detail="Admins cannot change their own role or active status",
        )
    if user_in.email:
        existing_user = crud.get_user_by_email(session=session, email=user_in.email)
        if existing_user and existing_user.id != user_id:
            raise HTTPException(
                status_code=409, detail="User with this email already exists"
            )

    values = user_in.model_dump(
        exclude_unset=True,
        exclude={"expected_access_version", "expected_profile_version"},
    )
    if "password" in values:
        values["hashed_password"] = get_password_hash(values.pop("password"))
    if not values:
        return db_user
    if not crud.update_user_columns(
        session=session,
        user_id=user_id,
        values=values,
        expected_access_version=user_in.expected_access_version,
        expected_profile_version=user_in.expected_profile_version,
    ):
        raise HTTPException(status_code=409, detail=VERSION_CONFLICT)
    session.refresh(db_user)
    return db_user


@router.delete("/{user_id}", dependencies=[Depends(require_admin)])
def delete_user(
    session: SessionDep, current_user: CurrentUser, user_id: uuid.UUID
) -> Message:
    """
    Delete a user.
    """
    user = session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user == current_user:
        raise HTTPException(
            status_code=403, detail="Admins are not allowed to delete themselves"
        )
    statement = delete(Item).where(col(Item.owner_id) == user_id)
    session.exec(statement)
    session.delete(user)
    session.commit()
    return Message(message="User deleted successfully")
