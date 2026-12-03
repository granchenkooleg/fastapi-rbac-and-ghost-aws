"""The user.version migration on a populated database (throwaway DB, see
test_user_role_migration.py for the fixture)."""

from alembic import command
from sqlalchemy import Engine, text

from tests.migrations.test_user_role_migration import (  # noqa: F401
    ROLE_REVISION,
    _alembic_config,
    migration_db,
)

VERSION_REVISION = "c4f8a2d61e93"


def _columns(engine: Engine) -> dict[str, tuple[str, str | None]]:
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT column_name, is_nullable, column_default"
                " FROM information_schema.columns WHERE table_name = 'user'"
            )
        ).all()
    return {r.column_name: (r.is_nullable, r.column_default) for r in rows}


def test_migration_adds_version_to_existing_users(migration_db: Engine) -> None:  # noqa: F811
    cfg = _alembic_config()
    command.upgrade(cfg, ROLE_REVISION)

    with migration_db.begin() as conn:
        conn.execute(
            text(
                'INSERT INTO "user" (id, email, is_active, role, hashed_password)'
                " VALUES (gen_random_uuid(), :email, true, :role, 'x')"
            ),
            [
                {"email": "admin@x.com", "role": "admin"},
                {"email": "member@x.com", "role": "member"},
            ],
        )

    command.upgrade(cfg, VERSION_REVISION)

    is_nullable, default = _columns(migration_db)["version"]
    assert is_nullable == "NO"
    assert default == "1"
    with migration_db.connect() as conn:
        rows = conn.execute(text('SELECT email, version FROM "user"')).all()
    assert {(r.email, r.version) for r in rows} == {
        ("admin@x.com", 1),
        ("member@x.com", 1),
    }

    # A row inserted without a version (old code still running) gets 1.
    with migration_db.begin() as conn:
        conn.execute(
            text(
                'INSERT INTO "user" (id, email, is_active, role, hashed_password)'
                " VALUES (gen_random_uuid(), 'late@x.com', true, 'member', 'x')"
            )
        )
        version = conn.execute(
            text("SELECT version FROM \"user\" WHERE email = 'late@x.com'")
        ).scalar_one()
    assert version == 1

    command.downgrade(cfg, ROLE_REVISION)
    assert "version" not in _columns(migration_db)
