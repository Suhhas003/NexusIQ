"""c5 chain anchors: each decision records the head hash and length of its approval and execution chains

Revision ID: 0008_c5_chain_anchors
Revises: 0007_c5_decisions
Create Date: 2026-12-04 12:30:00

Existing decisions are backfilled from their current trails. That is trust on first use: a tail deleted before this
migration cannot be detected afterwards.
"""
from alembic import op
import sqlalchemy as sa


revision = '0008_c5_chain_anchors'
down_revision = '0007_c5_decisions'
branch_labels = None
depends_on = None

_CHAINS = (("approval", "approvals"), ("execution", "execution_events"))


def upgrade() -> None:
    with op.batch_alter_table('decisions') as b:
        b.add_column(sa.Column('approval_head', sa.String(length=64), nullable=True))
        b.add_column(sa.Column('approval_count', sa.Integer(), nullable=False, server_default='0'))
        b.add_column(sa.Column('execution_head', sa.String(length=64), nullable=True))
        b.add_column(sa.Column('execution_count', sa.Integer(), nullable=False, server_default='0'))

    conn = op.get_bind()
    for chain, table in _CHAINS:
        rows = conn.execute(sa.text(
            f"SELECT t.decision_id, t.seq, t.entry_hash FROM {table} t "
            f"JOIN (SELECT decision_id, MAX(seq) AS seq FROM {table} GROUP BY decision_id) m "
            f"ON m.decision_id = t.decision_id AND m.seq = t.seq")).fetchall()
        for decision_id, seq, head in rows:
            conn.execute(sa.text(f"UPDATE decisions SET {chain}_head = :h, {chain}_count = :n WHERE id = :d"),
                         {"h": head, "n": seq, "d": decision_id})


def downgrade() -> None:
    with op.batch_alter_table('decisions') as b:
        for col in ('execution_count', 'execution_head', 'approval_count', 'approval_head'):
            b.drop_column(col)
