"""Add user.version for optimistic locking of admin user edits

Revision ID: c4f8a2d61e93
Revises: b7e3c1a9d2f4
Create Date: 2026-12-02 12:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c4f8a2d61e93'
down_revision = 'b7e3c1a9d2f4'
branch_labels = None
depends_on = None


def upgrade():
    # A constant server_default fills every existing row with 1 and needs no
    # table rewrite on Postgres 11+, so this is safe on a populated table.
    op.add_column(
        'user',
        sa.Column('version', sa.Integer(), nullable=False, server_default='1'),
    )


def downgrade():
    op.drop_column('user', 'version')
