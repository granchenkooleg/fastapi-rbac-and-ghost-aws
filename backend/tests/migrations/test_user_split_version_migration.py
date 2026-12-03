"""Splitting user.version into access_version and profile_version, on a
populated database (throwaway DB, see test_user_role_migration.py)."""

from alembic import command
from sqlalchemy import Engine, text

from tests.migrations.test_user_role_migration import (  # noqa: F401
    _alembic_config,
    migration_db,
)
from tests.migrations.test_user_version_migration import VERSION_REVISION, _columns

SPLIT_REVISION = "e7b2d4f1a8c3"


def test_migration_splits_version(migration_db: Engine) -> None:  # noqa: F811
    cfg = _alembic_config()
    command.upgrade(cfg, VERSION_REVISION)

    with migration_db.begin() as conn:
        conn.execute(
            text(
                'INSERT INTO "user" (id, email, is_active, role, hashed_password,'
                " version) VALUES (gen_random_uuid(), :email, true, 'member', 'x',"
                " :version)"
            ),
            [
                {"email": "fresh@x.com", "version": 1},
                {"email": "edited@x.com", "version": 5},
            ],
        )

    command.upgrade(cfg, SPLIT_REVISION)

    columns = _columns(migration_db)
    assert "version" not in columns
    assert columns["access_version"] == ("NO", "1")
    assert columns["profile_version"] == ("NO", "1")
    with migration_db.connect() as conn:
        rows = conn.execute(
            text('SELECT email, access_version, profile_version FROM "user"')
        ).all()
    # access_version keeps the old value, so it never goes backwards.
    assert {tuple(r) for r in rows} == {
        ("fresh@x.com", 1, 1),
        ("edited@x.com", 5, 1),
    }

    # A row inserted without the new columns (old code still running) gets 1.
    with migration_db.begin() as conn:
        conn.execute(
            text(
                'INSERT INTO "user" (id, email, is_active, role, hashed_password)'
                " VALUES (gen_random_uuid(), 'late@x.com', true, 'member', 'x')"
            )
        )
        # Edits after the upgrade.
        conn.execute(
            text(
                'UPDATE "user" SET access_version = 6, profile_version = 3'
                " WHERE email = 'edited@x.com'"
            )
        )
    with migration_db.connect() as conn:
        late = conn.execute(
            text(
                'SELECT access_version, profile_version FROM "user"'
                " WHERE email = 'late@x.com'"
            )
        ).one()
    assert tuple(late) == (1, 1)

    # Downgrade: version = access_version + profile_version - 1. It never goes
    # backwards, and equals a pre-upgrade form's version only if nothing changed.
    command.downgrade(cfg, VERSION_REVISION)
    columns = _columns(migration_db)
    assert "access_version" not in columns
    assert "profile_version" not in columns
    assert columns["version"] == ("NO", "1")
    with migration_db.connect() as conn:
        rows = conn.execute(text('SELECT email, version FROM "user"')).all()
    assert dict(rows) == {"fresh@x.com": 1, "edited@x.com": 8, "late@x.com": 1}
