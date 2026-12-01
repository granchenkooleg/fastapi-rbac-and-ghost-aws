"""Run the real Alembic chain on a separate throwaway database, so the shared
test DB is never downgraded underneath the other tests."""

from collections.abc import Generator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, make_url, text

from app.core.config import settings

PRE_ROLE_REVISION = "fe56fa70289e"
ROLE_REVISION = "b7e3c1a9d2f4"
DB_NAME = "app_migration_test"
BACKEND_DIR = Path(__file__).resolve().parents[2]


@pytest.fixture
def migration_db(monkeypatch: pytest.MonkeyPatch) -> Generator[Engine]:
    server_url = make_url(str(settings.DATABASE_URL))
    server = create_engine(server_url, isolation_level="AUTOCOMMIT")
    drop = text(f"DROP DATABASE IF EXISTS {DB_NAME} WITH (FORCE)")
    with server.connect() as conn:
        conn.execute(drop)
        conn.execute(text(f"CREATE DATABASE {DB_NAME}"))

    url = server_url.set(database=DB_NAME).render_as_string(hide_password=False)
    # alembic/env.py reads settings.DATABASE_URL; point it at the throwaway DB.
    monkeypatch.setattr(settings, "DATABASE_URL", url)
    engine = create_engine(url)
    yield engine

    engine.dispose()
    with server.connect() as conn:
        conn.execute(drop)
    server.dispose()


def _alembic_config() -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "app" / "alembic"))
    return cfg


def test_migration_maps_is_superuser_to_role(migration_db: Engine) -> None:
    cfg = _alembic_config()
    command.upgrade(cfg, PRE_ROLE_REVISION)

    # Existing users created with the old is_superuser model.
    with migration_db.begin() as conn:
        conn.execute(
            text(
                'INSERT INTO "user" (id, email, is_active, is_superuser, hashed_password)'
                " VALUES (gen_random_uuid(), :email, :active, :su, 'x')"
            ),
            [
                {"email": "admin@x.com", "active": True, "su": True},
                {"email": "inactive-admin@x.com", "active": False, "su": True},
                {"email": "user@x.com", "active": True, "su": False},
                {"email": "inactive-user@x.com", "active": False, "su": False},
            ],
        )

    command.upgrade(cfg, ROLE_REVISION)

    with migration_db.connect() as conn:
        rows = conn.execute(text('SELECT email, is_active, role FROM "user"')).all()
        columns = conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns"
                " WHERE table_name = 'user'"
            )
        ).scalars()
        assert "is_superuser" not in set(columns)
    assert {(r.email, r.is_active, r.role) for r in rows} == {
        ("admin@x.com", True, "admin"),
        ("inactive-admin@x.com", False, "admin"),
        ("user@x.com", True, "member"),
        ("inactive-user@x.com", False, "member"),
    }

    # Downgrade restores is_superuser from role; a manager becomes a regular user.
    with migration_db.begin() as conn:
        conn.execute(
            text("UPDATE \"user\" SET role = 'manager' WHERE email = 'user@x.com'")
        )
    command.downgrade(cfg, PRE_ROLE_REVISION)

    with migration_db.connect() as conn:
        rows = conn.execute(text('SELECT email, is_superuser FROM "user"')).all()
    assert dict(rows) == {
        "admin@x.com": True,
        "inactive-admin@x.com": True,
        "user@x.com": False,
        "inactive-user@x.com": False,
    }
