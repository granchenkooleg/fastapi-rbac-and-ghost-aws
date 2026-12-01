import logging
from collections.abc import Generator

import pytest
from sqlmodel import Session, col, delete, select

from app.core.config import settings
from app.models import User
from app.seed_demo_users import (
    DEMO_PASSWORD,
    DEMO_USERS,
    SeedRefused,
    main,
    seed_demo_users,
)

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


@pytest.fixture
def seed_logger_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    # tests/migrations runs alembic/env.py in-process; its fileConfig() disables
    # loggers that already exist, including this module's. Re-enable it here.
    monkeypatch.setattr(logging.getLogger("app.seed_demo_users"), "disabled", False)


@pytest.mark.usefixtures("clean_demo_users", "seed_logger_enabled")
def test_main_exits_1_outside_development(
    db: Session, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(settings, "FASTAPI_ENV", None)

    with caplog.at_level(logging.INFO, logger="app.seed_demo_users"):
        with pytest.raises(SystemExit) as exc_info:
            main()

    assert exc_info.value.code == 1
    assert "Refusing to seed demo users" in caplog.text
    users = db.exec(select(User).where(col(User.email).in_(DEMO_EMAILS))).all()
    assert users == []


@pytest.mark.usefixtures("clean_demo_users", "seed_logger_enabled")
def test_main_seeds_and_logs_each_user(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(settings, "FASTAPI_ENV", "development")

    with caplog.at_level(logging.INFO, logger="app.seed_demo_users"):
        main()
    for email, role, _ in DEMO_USERS:
        assert f"{email} [{role.value}]: created" in caplog.text
    assert DEMO_PASSWORD in caplog.text

    caplog.clear()
    with caplog.at_level(logging.INFO, logger="app.seed_demo_users"):
        main()
    for email, role, _ in DEMO_USERS:
        assert f"{email} [{role.value}]: skipped (already exists)" in caplog.text
