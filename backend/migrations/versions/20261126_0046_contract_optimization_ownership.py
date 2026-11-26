"""Contract optimization ownership after all pre-expansion writers retire."""

import sqlalchemy as sa
from alembic import op

revision = "20261126_0046"
down_revision = "20261126_0045"
branch_labels = None
depends_on = None

LEGACY = "00000000-0000-4000-8000-000000000301"
TABLE = "optimization_requests"
PRIMARY_KEY = "pk_optimization_requests"
BRIDGE_CHECK = "ck_optimization_requests__bridge_legacy_only"


def upgrade() -> None:
    op.execute(sa.text(f"LOCK TABLE {TABLE} IN ACCESS EXCLUSIVE MODE"))
    op.alter_column(TABLE, "organization_id", server_default=None)
    op.drop_constraint(PRIMARY_KEY, TABLE, type_="primary")
    op.create_primary_key(
        PRIMARY_KEY, TABLE, ["organization_id", "user_id", "request_key"]
    )
    op.drop_constraint(op.f(BRIDGE_CHECK), TABLE, type_="check")


def downgrade() -> None:
    op.execute(sa.text(f"LOCK TABLE {TABLE} IN ACCESS EXCLUSIVE MODE"))
    op.execute(
        sa.text(f"""
        DO $loadx_g05c$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM {TABLE}
                WHERE organization_id <> CAST('{LEGACY}' AS uuid)
            ) OR EXISTS (
                SELECT 1 FROM {TABLE}
                GROUP BY user_id, request_key HAVING count(*) > 1
            ) THEN
                RAISE EXCEPTION 'G05-C contract downgrade refused: non-legacy requests or colliding legacy identities cannot be collapsed.';
            END IF;
        END
        $loadx_g05c$;
    """)
    )
    op.create_check_constraint(
        op.f(BRIDGE_CHECK),
        TABLE,
        sa.text(f"organization_id = CAST('{LEGACY}' AS uuid)"),
    )
    op.alter_column(TABLE, "organization_id", server_default=sa.text(f"'{LEGACY}'"))
    op.drop_constraint(PRIMARY_KEY, TABLE, type_="primary")
    op.create_primary_key(PRIMARY_KEY, TABLE, ["user_id", "request_key"])
