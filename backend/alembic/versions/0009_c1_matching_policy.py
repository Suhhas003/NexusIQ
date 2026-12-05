"""c1 matching policy: the purchase-to-pay matching policy of an event-log case

Revision ID: 0009_c1_matching_policy
Revises: 0008_c5_chain_anchors
Create Date: 2026-12-05 18:00:00

Optional. Existing events keep NULL and are checked against the standard reference process, as before.
"""
from alembic import op
import sqlalchemy as sa


revision = '0009_c1_matching_policy'
down_revision = '0008_c5_chain_anchors'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('process_events') as b:
        b.add_column(sa.Column('matching_policy', sa.String(length=30), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('process_events') as b:
        b.drop_column('matching_policy')
