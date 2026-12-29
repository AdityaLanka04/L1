"""School single sign-on (OIDC), verified domains and SCIM directory sync."""
from alembic import op
import sqlalchemy as sa

revision = 'e5s20261228'
down_revision = 'd4g20261226'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('organization_domains',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('organization_id', sa.Integer(), sa.ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False),
        sa.Column('domain', sa.String(253), nullable=False),
        sa.Column('verification_token', sa.String(64), nullable=False),
        sa.Column('verified_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('organization_id', 'domain', name='uq_organization_domain'))
    op.create_index('ix_organization_domains_organization_id', 'organization_domains', ['organization_id'])
    op.create_index('ix_organization_domains_domain', 'organization_domains', ['domain'])
    op.create_table('organization_sso',
        sa.Column('organization_id', sa.Integer(), sa.ForeignKey('organizations.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('provider', sa.String(30), nullable=False, server_default='oidc'),
        sa.Column('issuer', sa.String(300), nullable=False),
        sa.Column('client_id', sa.String(255), nullable=False),
        sa.Column('client_secret_encrypted', sa.Text(), nullable=False),
        sa.Column('authorization_endpoint', sa.String(500), nullable=False),
        sa.Column('token_endpoint', sa.String(500), nullable=False),
        sa.Column('jwks_uri', sa.String(500), nullable=False),
        sa.Column('token_auth_method', sa.String(30), nullable=False, server_default='client_secret_basic'),
        sa.Column('default_role', sa.String(20), nullable=False, server_default='student'),
        sa.Column('auto_provision', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('enforced', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('status', sa.String(20), nullable=False, server_default='draft'),
        sa.Column('last_login_at', sa.DateTime(), nullable=True),
        sa.Column('updated_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.now()))
    op.create_table('organization_identities',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('organization_id', sa.Integer(), sa.ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('source', sa.String(10), nullable=False),
        sa.Column('subject', sa.String(255), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('last_seen_at', sa.DateTime(), nullable=True),
        sa.UniqueConstraint('organization_id', 'source', 'subject', name='uq_organization_identity'))
    op.create_index('ix_organization_identities_organization_id', 'organization_identities', ['organization_id'])
    op.create_index('ix_organization_identities_user_id', 'organization_identities', ['user_id'])
    op.create_table('sso_login_states',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('state_hash', sa.String(64), nullable=False, unique=True),
        sa.Column('organization_id', sa.Integer(), sa.ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False),
        sa.Column('nonce', sa.String(64), nullable=False),
        sa.Column('code_verifier', sa.String(128), nullable=False),
        sa.Column('return_to', sa.String(300), nullable=True),
        sa.Column('expires_at', sa.DateTime(), nullable=False),
        sa.Column('used_at', sa.DateTime(), nullable=True))
    op.create_table('organization_scim_tokens',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('organization_id', sa.Integer(), sa.ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False),
        sa.Column('token_hash', sa.String(64), nullable=False, unique=True),
        sa.Column('prefix', sa.String(16), nullable=False),
        sa.Column('label', sa.String(80), nullable=False),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('last_used_at', sa.DateTime(), nullable=True),
        sa.Column('revoked_at', sa.DateTime(), nullable=True))
    op.create_index('ix_organization_scim_tokens_organization_id', 'organization_scim_tokens', ['organization_id'])


def downgrade():
    op.drop_index('ix_organization_scim_tokens_organization_id', table_name='organization_scim_tokens')
    op.drop_table('organization_scim_tokens')
    op.drop_table('sso_login_states')
    op.drop_index('ix_organization_identities_user_id', table_name='organization_identities')
    op.drop_index('ix_organization_identities_organization_id', table_name='organization_identities')
    op.drop_table('organization_identities')
    op.drop_table('organization_sso')
    op.drop_index('ix_organization_domains_domain', table_name='organization_domains')
    op.drop_index('ix_organization_domains_organization_id', table_name='organization_domains')
    op.drop_table('organization_domains')
