"""Reply rate: researched evidence, claim checks, typed steps, send windows, reply branching, sequential A/B

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-04 18:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('evidence',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('workspace_id', sa.UUID(), nullable=False),
    sa.Column('lead_id', sa.UUID(), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('source_url', sa.String(length=1000), nullable=False),
    sa.Column('published_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('found_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['lead_id'], ['leads.id'], ),
    sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_evidence_lead_id'), 'evidence', ['lead_id'], unique=False)
    op.create_index(op.f('ix_evidence_workspace_id'), 'evidence', ['workspace_id'], unique=False)
    op.add_column('leads', sa.Column('website', sa.String(length=500), nullable=True))
    op.add_column('leads', sa.Column('timezone', sa.String(length=64), nullable=True))
    op.add_column('email_logs', sa.Column('evidence_id', sa.UUID(), nullable=True))
    op.add_column('email_logs', sa.Column('evidence_url', sa.String(length=1000), nullable=True))
    op.add_column('email_logs', sa.Column('claim_check', sa.JSON(), nullable=True))
    op.add_column('email_logs', sa.Column('step_type', sa.String(length=20), nullable=True))
    op.add_column('email_logs', sa.Column('reply_class', sa.String(length=20), nullable=True))
    op.create_foreign_key('email_logs_evidence_id_fkey', 'email_logs', 'evidence', ['evidence_id'], ['id'], ondelete='SET NULL')
    op.add_column('campaigns', sa.Column('send_window', sa.String(length=20), server_default='9-17', nullable=False))
    op.add_column('campaigns', sa.Column('timezone', sa.String(length=64), server_default='UTC', nullable=False))
    op.add_column('ab_tests', sa.Column('p_value', sa.Float(), nullable=True))
    op.add_column('review_queue', sa.Column('kind', sa.String(length=20), server_default='email', nullable=False))
    op.add_column('review_queue', sa.Column('in_reply_to', sa.String(length=500), nullable=True))


def downgrade() -> None:
    op.drop_column('review_queue', 'in_reply_to')
    op.drop_column('review_queue', 'kind')
    op.drop_column('ab_tests', 'p_value')
    op.drop_column('campaigns', 'timezone')
    op.drop_column('campaigns', 'send_window')
    op.drop_constraint('email_logs_evidence_id_fkey', 'email_logs', type_='foreignkey')
    op.drop_column('email_logs', 'reply_class')
    op.drop_column('email_logs', 'step_type')
    op.drop_column('email_logs', 'claim_check')
    op.drop_column('email_logs', 'evidence_url')
    op.drop_column('email_logs', 'evidence_id')
    op.drop_column('leads', 'timezone')
    op.drop_column('leads', 'website')
    op.drop_index(op.f('ix_evidence_workspace_id'), table_name='evidence')
    op.drop_index(op.f('ix_evidence_lead_id'), table_name='evidence')
    op.drop_table('evidence')
