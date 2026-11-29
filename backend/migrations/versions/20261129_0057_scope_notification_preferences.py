"""Scope operational notification preferences to an organization membership."""

import sqlalchemy as sa
from alembic import op

revision = "20261129_0057"
down_revision = "20261129_0056"
branch_labels = None
depends_on = None

LEGACY = "00000000-0000-4000-8000-000000000301"


def upgrade() -> None:
    op.execute(
        "LOCK TABLE notification_preferences, organization_memberships IN SHARE ROW EXCLUSIVE MODE"
    )
    op.execute(
        sa.text(f"""
        DO $guard$ BEGIN
          IF EXISTS (
            SELECT 1 FROM notification_preferences p
            LEFT JOIN organization_memberships m
              ON m.user_id = p.user_id AND m.organization_id = '{LEGACY}'
            WHERE p.category <> 'SECURITY' AND m.user_id IS NULL
          ) THEN RAISE EXCEPTION 'G10 preference ownership cannot be proven'; END IF;
        END $guard$;
    """)
    )
    op.create_table(
        "organization_notification_preferences",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("category", sa.String(24), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "organization_id",
            "user_id",
            "category",
            name="uq_organization_notification_preferences__scope_category",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["organization_id", "user_id"],
            [
                "organization_memberships.organization_id",
                "organization_memberships.user_id",
            ],
            name="fk_organization_notification_preferences__membership",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "category IN ('TRIPS','OCCURRENCES')", name="category_allowed"
        ),
    )
    op.execute(
        sa.text(f"""
        INSERT INTO organization_notification_preferences
          (id, organization_id, user_id, category, enabled, updated_at)
        SELECT gen_random_uuid(), '{LEGACY}', user_id, category, enabled, updated_at
        FROM notification_preferences WHERE category IN ('TRIPS','OCCURRENCES');
        DELETE FROM notification_preferences WHERE category IN ('TRIPS','OCCURRENCES');
    """)
    )
    op.create_check_constraint(
        "operational_preferences_moved",
        "notification_preferences",
        "category = 'SECURITY'",
    )


def downgrade() -> None:
    op.execute(
        "LOCK TABLE notification_preferences, organization_notification_preferences IN SHARE ROW EXCLUSIVE MODE"
    )
    op.execute(
        sa.text(f"""
        DO $guard$ BEGIN
          IF EXISTS (SELECT 1 FROM organization_notification_preferences WHERE organization_id <> '{LEGACY}')
          THEN RAISE EXCEPTION 'G10 preference downgrade refused: non-legacy rows exist'; END IF;
        END $guard$;
    """)
    )
    op.drop_constraint(
        op.f("ck_notification_preferences__operational_preferences_moved"),
        "notification_preferences",
        type_="check",
    )
    op.execute("""
        INSERT INTO notification_preferences (user_id, category, enabled, updated_at)
        SELECT user_id, category, enabled, updated_at FROM organization_notification_preferences
    """)
    op.drop_table("organization_notification_preferences")
