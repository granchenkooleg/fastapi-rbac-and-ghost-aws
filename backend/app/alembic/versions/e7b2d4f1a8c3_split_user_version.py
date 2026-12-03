"""Split user.version into access_version and profile_version

Revision ID: e7b2d4f1a8c3
Revises: c4f8a2d61e93
Create Date: 2026-12-03 21:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'e7b2d4f1a8c3'
down_revision = 'c4f8a2d61e93'
branch_labels = None
depends_on = None


def upgrade():
    # Both steps change only the catalog on Postgres 11+ (no table rewrite, no
    # data copy), so this is safe on a populated table. access_version keeps
    # each row's old value, so it never goes backwards. profile_version can
    # start at 1: no client holds a profile version yet.
    op.alter_column('user', 'version', new_column_name='access_version')
    op.add_column(
        'user',
        sa.Column('profile_version', sa.Integer(), nullable=False, server_default='1'),
    )


def downgrade():
    # access_version + profile_version - 1 never goes backwards, and equals a
    # pre-upgrade form's version only if the user wasn't edited since.
    op.execute(
        'UPDATE "user" SET access_version = access_version + profile_version - 1'
        ' WHERE profile_version > 1'
    )
    op.drop_column('user', 'profile_version')
    op.alter_column('user', 'access_version', new_column_name='version')
