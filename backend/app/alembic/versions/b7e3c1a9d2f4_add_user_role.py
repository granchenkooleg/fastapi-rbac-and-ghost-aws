"""Add user role (admin/manager/member), replacing is_superuser

Revision ID: b7e3c1a9d2f4
Revises: fe56fa70289e
Create Date: 2026-11-30 12:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b7e3c1a9d2f4'
down_revision = 'fe56fa70289e'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('user', sa.Column('role', sa.String(length=20), nullable=True))

    # Backfill: exact 1:1 mapping of the old privilege. Nobody becomes manager.
    op.execute(
        """UPDATE "user" SET role = CASE WHEN is_superuser THEN 'admin' ELSE 'member' END"""
    )

    # Verify before dropping is_superuser. Raising aborts the whole migration
    # transaction (Postgres DDL is transactional), so is_superuser stays intact.
    conn = op.get_bind()
    superusers, regular, admins, members, total = conn.execute(
        sa.text(
            """
            SELECT count(*) FILTER (WHERE is_superuser),
                   count(*) FILTER (WHERE NOT is_superuser),
                   count(*) FILTER (WHERE role = 'admin'),
                   count(*) FILTER (WHERE role = 'member'),
                   count(*)
            FROM "user"
            """
        )
    ).one()
    if (admins, members) != (superusers, regular) or admins + members != total:
        raise RuntimeError(
            f"Role backfill mismatch: superusers={superusers} admins={admins}, "
            f"regular={regular} members={members}, total={total}"
        )

    op.alter_column('user', 'role', nullable=False, server_default='member')
    op.create_check_constraint(
        'ck_user_role', 'user', "role IN ('admin', 'manager', 'member')"
    )
    op.drop_column('user', 'is_superuser')


def downgrade():
    # Lossy: managers become regular (non-superuser) users.
    op.add_column('user', sa.Column('is_superuser', sa.Boolean(), nullable=True))
    op.execute("""UPDATE "user" SET is_superuser = (role = 'admin')""")
    op.alter_column('user', 'is_superuser', nullable=False)
    op.drop_constraint('ck_user_role', 'user', type_='check')
    op.drop_column('user', 'role')
