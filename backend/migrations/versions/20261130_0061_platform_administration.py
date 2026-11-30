"""Separate global control plane, test-only onboarding and immutable platform audit."""

import sqlalchemy as sa
from alembic import op

revision = "20261130_0061"
down_revision = "20261130_0060"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "organizations",
        sa.Column("test_only", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "organizations",
        sa.Column("test_access_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        op.f("ck_organizations__test_access"),
        "organizations",
        "(test_only AND test_access_expires_at IS NOT NULL) OR (NOT test_only AND test_access_expires_at IS NULL)",
    )
    op.execute(
        "\nCREATE TABLE platform_audit_events (\n\tid UUID NOT NULL, \n\tactor_id UUID, \n\taction VARCHAR(64) NOT NULL, \n\ttarget_id UUID, \n\ttarget_organization_id UUID, \n\treason VARCHAR(255) NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tCONSTRAINT pk_platform_audit_events PRIMARY KEY (id)\n)\n\n"
    )
    op.execute(
        "CREATE INDEX ix_platform_audit_events__target_organization_id ON platform_audit_events (target_organization_id)"
    )
    op.execute(
        "CREATE INDEX ix_platform_audit_events__action ON platform_audit_events (action)"
    )
    op.execute(
        "\nCREATE TABLE platform_settings (\n\tkey VARCHAR(64) NOT NULL, \n\tvalue VARCHAR(255) NOT NULL, \n\tupdated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tCONSTRAINT pk_platform_settings PRIMARY KEY (key), \n\tCONSTRAINT ck_platform_settings__keys_allowed CHECK (key IN ('registration_open','support_contact'))\n)\n\n"
    )
    op.execute(
        "\nCREATE TABLE organization_registration_requests (\n\tid UUID NOT NULL, \n\tlegal_name VARCHAR(160) NOT NULL, \n\tdisplay_name VARCHAR(160) NOT NULL, \n\temail VARCHAR(255) NOT NULL, \n\tstatus VARCHAR(16) NOT NULL, \n\tverification_hash VARCHAR(64), \n\tverification_expires_at TIMESTAMP WITH TIME ZONE, \n\tverified_at TIMESTAMP WITH TIME ZONE, \n\tapproved_organization_id UUID, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tCONSTRAINT pk_organization_registration_requests PRIMARY KEY (id), \n\tCONSTRAINT ck_organization_registration_requests__status_allowed CHECK (status IN ('UNVERIFIED','PENDING','APPROVED','REJECTED')), \n\tCONSTRAINT uq_organization_registration_requests__verification_hash UNIQUE (verification_hash), \n\tCONSTRAINT fk_organization_registration_requests__organizations FOREIGN KEY(approved_organization_id) REFERENCES organizations (id) ON DELETE RESTRICT\n)\n\n"
    )
    op.execute(
        "\nCREATE TABLE platform_sessions (\n\tid UUID NOT NULL, \n\tuser_id UUID NOT NULL, \n\ttoken_hash VARCHAR(64) NOT NULL, \n\tsecurity_version INTEGER NOT NULL, \n\tpassword_fingerprint VARCHAR(64) NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tlast_seen_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\texpires_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\trevoked_at TIMESTAMP WITH TIME ZONE, \n\tCONSTRAINT pk_platform_sessions PRIMARY KEY (id), \n\tCONSTRAINT ck_platform_sessions__session_security CHECK (expires_at > created_at AND security_version >= 0 AND length(token_hash)=64 AND length(password_fingerprint)=64), \n\tCONSTRAINT fk_platform_sessions__users FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE, \n\tCONSTRAINT uq_platform_sessions__token_hash UNIQUE (token_hash)\n)\n\n"
    )
    op.execute(
        "CREATE INDEX ix_platform_sessions__user_id ON platform_sessions (user_id)"
    )
    op.execute(
        "\nCREATE TABLE platform_support_authorizations (\n\tid UUID NOT NULL, \n\ttarget_organization_id UUID NOT NULL, \n\tevent_id UUID NOT NULL, \n\trequested_by_user_id UUID NOT NULL, \n\tapproved_by_user_id UUID, \n\treason VARCHAR(255) NOT NULL, \n\tstatus VARCHAR(16) NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\texpires_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tconsumed_at TIMESTAMP WITH TIME ZONE, \n\tCONSTRAINT pk_platform_support_authorizations PRIMARY KEY (id), \n\tCONSTRAINT fk_platform_support_authorizations__organization_event FOREIGN KEY(target_organization_id, event_id) REFERENCES outbox_events (organization_id, id) ON DELETE RESTRICT, \n\tCONSTRAINT ck_platform_support_authorizations__bounded_expiration CHECK (expires_at > created_at AND expires_at <= created_at + interval '1 hour'), \n\tCONSTRAINT ck_platform_support_authorizations__status_allowed CHECK (status IN ('REQUESTED','APPROVED','REVOKED','CONSUMED')), \n\tCONSTRAINT ck_platform_support_authorizations__independent_approval CHECK (approved_by_user_id IS NULL OR approved_by_user_id <> requested_by_user_id), \n\tCONSTRAINT fk_platform_support_authorizations__organizations FOREIGN KEY(target_organization_id) REFERENCES organizations (id) ON DELETE RESTRICT\n)\n\n"
    )
    op.execute(
        "CREATE INDEX ix_platform_support_authorizations__target_organization_id ON platform_support_authorizations (target_organization_id)"
    )
    op.execute(
        """CREATE FUNCTION loadx_platform_audit_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'platform audit is append-only'; END $$"""
    )
    op.execute(
        "CREATE TRIGGER platform_audit_immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON platform_audit_events FOR EACH STATEMENT EXECUTE FUNCTION loadx_platform_audit_immutable()"
    )


def downgrade():
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM platform_audit_events) THEN RAISE EXCEPTION 'platform audit prevents downgrade'; END IF; END $$"
    )
    op.drop_table("platform_support_authorizations")
    op.drop_table("organization_registration_requests")
    op.drop_table("platform_sessions")
    op.drop_table("platform_settings")
    op.drop_table("platform_audit_events")
    op.execute("DROP FUNCTION loadx_platform_audit_immutable()")
    op.drop_constraint(
        op.f("ck_organizations__test_access"), "organizations", type_="check"
    )
    op.drop_column("organizations", "test_access_expires_at")
    op.drop_column("organizations", "test_only")
