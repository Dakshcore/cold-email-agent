"""Compliance: suppression list, per-country rules on leads, append-only audit record

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-04 21:00:00.000000
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None

LEAD_COLUMNS = (
    ('source', sa.String(length=500)), ('country', sa.String(length=2)), ('country_from', sa.String(length=20)),
    ('subscriber_type', sa.String(length=20)), ('address_source', sa.String(length=1000)), ('consent_at', sa.DateTime(timezone=True)),
    ('consent_source', sa.String(length=1000)), ('legal_basis', sa.String(length=40)), ('send_block', sa.String(length=500)),
)


def upgrade() -> None:
    op.create_table('suppressions',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('workspace_id', sa.UUID(), nullable=False),
    sa.Column('value', sa.String(length=255), nullable=False),
    sa.Column('kind', sa.String(length=10), nullable=False),
    sa.Column('reason', sa.String(length=20), nullable=False),
    sa.Column('applies_to_all', sa.Boolean(), nullable=False),
    sa.Column('note', sa.String(length=500), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('workspace_id', 'value', name='uq_suppressions_workspace_value')
    )
    op.create_index(op.f('ix_suppressions_workspace_id'), 'suppressions', ['workspace_id'], unique=False)
    op.create_index(op.f('ix_suppressions_value'), 'suppressions', ['value'], unique=False)
    op.create_table('audit_events',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('workspace_id', sa.UUID(), nullable=False),
    sa.Column('lead_id', sa.UUID(), nullable=True),
    sa.Column('email', sa.String(length=255), nullable=True),
    sa.Column('kind', sa.String(length=40), nullable=False),
    sa.Column('detail', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('prev_hash', sa.String(length=64), nullable=False),
    sa.Column('hash', sa.String(length=64), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_audit_events_workspace_id'), 'audit_events', ['workspace_id'], unique=False)
    op.create_index(op.f('ix_audit_events_lead_id'), 'audit_events', ['lead_id'], unique=False)
    op.create_index(op.f('ix_audit_events_email'), 'audit_events', ['email'], unique=False)
    for name, kind in LEAD_COLUMNS: op.add_column('leads', sa.Column(name, kind, nullable=True))
    op.add_column('email_logs', sa.Column('jurisdiction', sa.String(length=2), nullable=True))
    op.add_column('email_logs', sa.Column('legal_basis', sa.String(length=40), nullable=True))
    # The audit record is append-only. The application never changes or deletes a row; this makes the database refuse it too.
    op.execute("""
        CREATE FUNCTION audit_events_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'audit_events is append-only: % refused', TG_OP; END $$;
    """)
    op.execute("CREATE TRIGGER audit_events_no_change BEFORE UPDATE OR DELETE ON audit_events FOR EACH ROW EXECUTE FUNCTION audit_events_append_only()")
    op.execute("CREATE TRIGGER audit_events_no_truncate BEFORE TRUNCATE ON audit_events FOR EACH STATEMENT EXECUTE FUNCTION audit_events_append_only()")
    # Opt-outs and bounces recorded before this migration become suppression entries for every workspace.
    op.execute("""
        INSERT INTO suppressions (id, workspace_id, value, kind, reason, applies_to_all, note, created_at)
        SELECT DISTINCT ON (workspace_id, lower(email)) gen_random_uuid(), workspace_id, lower(email), 'email',
               CASE WHEN status = 'BOUNCED' THEN 'bounce' ELSE 'unsubscribe' END, true, 'carried over from the lead record', now()
        FROM leads WHERE status IN ('UNSUBSCRIBED', 'BOUNCED') OR do_not_contact
        ON CONFLICT ON CONSTRAINT uq_suppressions_workspace_value DO NOTHING
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS audit_events_no_truncate ON audit_events")
    op.execute("DROP TRIGGER IF EXISTS audit_events_no_change ON audit_events")
    op.execute("DROP FUNCTION IF EXISTS audit_events_append_only()")
    op.drop_column('email_logs', 'legal_basis')
    op.drop_column('email_logs', 'jurisdiction')
    for name, _ in reversed(LEAD_COLUMNS): op.drop_column('leads', name)
    op.drop_index(op.f('ix_audit_events_email'), table_name='audit_events')
    op.drop_index(op.f('ix_audit_events_lead_id'), table_name='audit_events')
    op.drop_index(op.f('ix_audit_events_workspace_id'), table_name='audit_events')
    op.drop_table('audit_events')
    op.drop_index(op.f('ix_suppressions_value'), table_name='suppressions')
    op.drop_index(op.f('ix_suppressions_workspace_id'), table_name='suppressions')
    op.drop_table('suppressions')
