"""Review before sending, mailbox trust, and honest open and click counts

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-05 10:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('campaigns', sa.Column('auto_send', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('review_queue', sa.Column('step', sa.Integer(), nullable=True))
    op.add_column('review_queue', sa.Column('sender', sa.String(length=255), nullable=True))
    op.add_column('review_queue', sa.Column('held_because', sa.String(length=255), nullable=True))
    op.add_column('review_queue', sa.Column('meta', sa.JSON(), nullable=True))
    op.add_column('review_queue', sa.Column('email_log_id', sa.UUID(), nullable=True))
    op.create_foreign_key('fk_review_queue_email_log', 'review_queue', 'email_logs', ['email_log_id'], ['id'], ondelete='SET NULL')
    op.create_index('ix_review_queue_lead_campaign_step', 'review_queue', ['lead_id', 'campaign_id', 'step'])
    op.add_column('email_logs', sa.Column('human_opened', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('email_logs', sa.Column('human_opened_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('email_logs', sa.Column('human_clicked', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('email_logs', sa.Column('human_clicked_at', sa.DateTime(timezone=True), nullable=True))
    op.create_table('tracking_events',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('email_log_id', sa.UUID(), nullable=True),
    sa.Column('kind', sa.String(length=10), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('user_agent', sa.String(length=300), nullable=True),
    sa.Column('url', sa.Text(), nullable=True),
    sa.Column('machine', sa.Boolean(), nullable=False),
    sa.Column('reason', sa.String(length=40), nullable=True),
    sa.ForeignKeyConstraint(['email_log_id'], ['email_logs.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_tracking_events_email_log_id'), 'tracking_events', ['email_log_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_tracking_events_email_log_id'), table_name='tracking_events')
    op.drop_table('tracking_events')
    for c in ('human_clicked_at', 'human_clicked', 'human_opened_at', 'human_opened'):
        op.drop_column('email_logs', c)
    op.drop_index('ix_review_queue_lead_campaign_step', table_name='review_queue')
    op.drop_constraint('fk_review_queue_email_log', 'review_queue', type_='foreignkey')
    for c in ('email_log_id', 'meta', 'held_because', 'sender', 'step'):
        op.drop_column('review_queue', c)
    op.drop_column('campaigns', 'auto_send')
