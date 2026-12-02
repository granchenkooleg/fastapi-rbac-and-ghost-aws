"""Create one demo user per role so a reviewer can try admin/manager/member.

Run inside the local stack:

    docker compose exec backend python -m app.seed_demo_users

Local development only: refuses to run unless FASTAPI_ENV=development.
Idempotent: existing emails are skipped, never updated, and the
FIRST_SUPERUSER account is never touched.
"""

import logging
import sys

from sqlmodel import Session

from app import crud
from app.core.config import settings
from app.core.db import engine
from app.models import UserCreate, UserRole

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Documented in README.md; not a secret. Demo users exist only locally.
DEMO_PASSWORD = "demo-password-123"

DEMO_USERS: list[tuple[str, UserRole, str]] = [
    ("demo-admin@example.com", UserRole.admin, "Demo Admin"),
    ("demo-manager@example.com", UserRole.manager, "Demo Manager"),
    ("demo-member@example.com", UserRole.member, "Demo Member"),
]


class SeedRefused(RuntimeError):
    pass


def seed_demo_users(session: Session) -> list[str]:
    """Create missing demo users; return the emails that were created."""
    if settings.FASTAPI_ENV != "development":
        raise SeedRefused(
            "Refusing to seed demo users: FASTAPI_ENV is "
            f"{settings.FASTAPI_ENV!r}, expected 'development'."
        )
    created: list[str] = []
    for email, role, full_name in DEMO_USERS:
        if email == settings.FIRST_SUPERUSER:
            continue
        if crud.get_user_by_email(session=session, email=email):
            continue
        user_in = UserCreate(
            email=email, password=DEMO_PASSWORD, role=role, full_name=full_name
        )
        crud.create_user(session=session, user_create=user_in)
        created.append(email)
    return created


def main() -> None:
    try:
        with Session(engine) as session:
            created = seed_demo_users(session)
    except SeedRefused as exc:
        logger.error(str(exc))
        sys.exit(1)
    for email, role, _ in DEMO_USERS:
        status = "created" if email in created else "skipped (already exists)"
        logger.info("%s [%s]: %s", email, role.value, status)
    logger.info("Demo password for all demo users: %s", DEMO_PASSWORD)


if __name__ == "__main__":
    main()
