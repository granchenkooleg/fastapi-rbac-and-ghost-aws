from collections.abc import Generator

import pytest
from sqlmodel import Session, col, delete, select

from app.core.config import settings
from app.models import User
from app.seed_demo_users import DEMO_USERS, SeedRefused, seed_demo_users

DEMO_EMAILS = [email for email, _, _ in DEMO_USERS]


@pytest.fixture
def clean_demo_users(db: Session) -> Generator[None]:
    db.execute(delete(User).where(col(User.email).in_(DEMO_EMAILS)))
    db.commit()
    yield
    db.execute(delete(User).where(col(User.email).in_(DEMO_EMAILS)))
    db.commit()


@pytest.mark.usefixtures("clean_demo_users")
def test_seed_twice_creates_each_user_once_with_role(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "FASTAPI_ENV", "development")

    assert seed_demo_users(db) == DEMO_EMAILS
    assert seed_demo_users(db) == []

    for email, role, _ in DEMO_USERS:
        users = db.exec(select(User).where(User.email == email)).all()
        assert len(users) == 1
        assert users[0].role == role


@pytest.mark.usefixtures("clean_demo_users")
def test_seed_refuses_outside_development(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "FASTAPI_ENV", None)

    with pytest.raises(SeedRefused):
        seed_demo_users(db)

    users = db.exec(select(User).where(col(User.email).in_(DEMO_EMAILS))).all()
    assert users == []
