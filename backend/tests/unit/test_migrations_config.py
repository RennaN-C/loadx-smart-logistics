import subprocess
import sys
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def test_alembic_config_points_to_migrations_folder() -> None:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))

    assert config.get_main_option("script_location") == "migrations"


def test_alembic_env_uses_application_metadata() -> None:
    env_file = BACKEND_ROOT / "migrations" / "env.py"
    env_content = env_file.read_text(encoding="utf-8")

    assert "from app.database.base import Base" in env_content
    assert "target_metadata = Base.metadata" in env_content
    assert (
        "from app.modules.load_planning import models as load_planning_models"
        in env_content
    )
    assert "from app.modules.orders import models as orders_models" in env_content
    assert (
        "from app.modules.organizations import models as organizations_models"
        in env_content
    )


def test_alembic_has_current_revision_head() -> None:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    script = ScriptDirectory.from_config(config)

    assert script.get_heads() == ["20261129_0059"]
    assert script.get_revision("20261129_0055").down_revision == "20261129_0054"
    assert script.get_revision("20261129_0054").down_revision == "20261129_0053"
    assert script.get_revision("20261129_0053").down_revision == "20261128_0052"
    assert script.get_revision("20261128_0052").down_revision == "20261128_0051"
    assert script.get_revision("20261128_0051").down_revision == "20261128_0050"
    assert script.get_revision("20261128_0050").down_revision == "20261126_0049"
    assert script.get_revision("20261126_0049").down_revision == "20261126_0048"
    assert script.get_revision("20261126_0048").down_revision == "20261126_0047"
    assert script.get_revision("20261126_0047").down_revision == "20261126_0046"
    assert script.get_revision("20261126_0046").down_revision == "20261126_0045"
    assert script.get_revision("20261126_0045").down_revision == "20261115_0044"
    assert script.get_revision("20261115_0044").down_revision == "20261115_0043"
    assert script.get_revision("20261115_0043").down_revision == "20261115_0042"
    assert script.get_revision("20261115_0042").down_revision == "20261115_0041"
    assert script.get_revision("20261115_0041").down_revision == "20261115_0040"
    assert script.get_revision("20261115_0040").down_revision == "20261115_0039"
    assert script.get_revision("20261115_0039").down_revision == "20261115_0038"
    assert script.get_revision("20261115_0038").down_revision == "20261115_0037"
    assert script.get_revision("20261115_0037").down_revision == "20261114_0036"
    assert script.get_revision("20261114_0036").down_revision == "20261023_0035"
    assert script.get_revision("20261023_0035").down_revision == "20261021_0034"
    assert script.get_revision("20261021_0033").down_revision == "20261021_0032"
    assert script.get_revision("20261021_0032").down_revision == "20261021_0031"
    assert script.get_revision("20261021_0031").down_revision == "20261021_0030"
    assert script.get_revision("20261021_0030").down_revision == "20261021_0029"
    assert script.get_revision("20261021_0029").down_revision == "20261020_0028"
    assert script.get_revision("20261020_0028").down_revision == "20261020_0027"
    assert script.get_revision("20261020_0027").down_revision == "20261020_0026"
    assert script.get_revision("20261020_0026").down_revision == "20261020_0025"
    assert script.get_revision("20261020_0025").down_revision == "20261016_0024"
    assert script.get_revision("20261016_0024").down_revision == "20261009_0023"
    assert script.get_revision("20261009_0023").down_revision == "20261009_0022"
    assert script.get_revision("20261009_0022").down_revision == "20261009_0021"
    assert script.get_revision("20261009_0021").down_revision == "20261009_0020"
    assert script.get_revision("20261009_0020").down_revision == "20261009_0019"
    assert script.get_revision("20261009_0019").down_revision == "20261009_0018"
    assert script.get_revision("20261009_0018").down_revision == "20261008_0017"
    assert script.get_revision("20261006_0012").down_revision == "20260830_0011"


def test_initial_migration_renders_expected_check_constraint_names() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
        cwd=BACKEND_ROOT,
        capture_output=True,
        check=True,
        text=True,
    )

    assert "CONSTRAINT ck_users__role_allowed" in result.stdout
    assert "CONSTRAINT ck_trucks__dimensions_positive" in result.stdout
    assert "CONSTRAINT ck_products__weight_positive" in result.stdout
    assert "CREATE TABLE orders" in result.stdout
    assert "CREATE TABLE order_items" in result.stdout
    assert "CONSTRAINT ck_orders__status_allowed" in result.stdout
    assert "CONSTRAINT fk_orders__customers" in result.stdout
    assert "CONSTRAINT fk_order_items__products" in result.stdout
    assert "CREATE TABLE status_history" in result.stdout
    assert "CONSTRAINT fk_status_history__users" in result.stdout
    assert "CREATE INDEX ix_status_history__entity" in result.stdout
    assert "CREATE TABLE audit_events" in result.stdout
    assert "CONSTRAINT fk_audit_events__users" in result.stdout
    assert "CONSTRAINT ck_audit_events__event_type_allowed" in result.stdout
    assert "CONSTRAINT ck_audit_events__entity_type_allowed" in result.stdout
    assert "CREATE INDEX ix_audit_events__entity" in result.stdout
    assert "CREATE INDEX ix_audit_events__actor_id" in result.stdout
    assert "CREATE INDEX ix_audit_events__created_at" in result.stdout
    assert "CREATE TABLE load_plans" in result.stdout
    assert "CREATE TABLE load_plan_orders" in result.stdout
    assert "CREATE TABLE load_plan_items" in result.stdout
    assert "CONSTRAINT ck_load_plans__status_allowed" in result.stdout
    assert "CONSTRAINT ck_load_plans__approval_consistent" in result.stdout
    assert "CONSTRAINT ck_load_plan_items__placed_or_rejected" in result.stdout
    assert "CONSTRAINT ck_load_plan_items__rotation_code_allowed" in result.stdout
    assert (
        "CONSTRAINT ck_load_plan_items__rotation_permission_consistent" in result.stdout
    )
    assert "CONSTRAINT ck_load_plan_items__rejection_reason_allowed" in result.stdout
    assert "CONSTRAINT fk_load_plan_items__order_items" in result.stdout
    assert "CONSTRAINT fk_load_plan_items__load_plan_orders" in result.stdout
    assert "CONSTRAINT fk_load_plan_items__order_item_provenance" in result.stdout
    assert "CONSTRAINT uq_order_items__id_order_product" in result.stdout
    assert "CONSTRAINT uq_load_plan_items__plan_item_volume" in result.stdout
    assert "CREATE TABLE auth_login_throttles" in result.stdout
    assert "CONSTRAINT ck_auth_login_throttles__scope_allowed" in result.stdout
    assert "CREATE TABLE auth_sessions" in result.stdout
    assert "DO $loadx$" in result.stdout
    assert (
        "Migration blocked: one or more auth sessions have no organization context."
        in result.stdout
    )
    assert (
        "ALTER TABLE auth_sessions ALTER COLUMN active_organization_id SET NOT NULL"
        in result.stdout
    )
    assert "CREATE TABLE external_commands" in result.stdout
    assert "uq_external_commands__integration_id_event_hash" in result.stdout
    assert "CONSTRAINT fk_auth_sessions__users" in result.stdout
    assert "CONSTRAINT uq_auth_sessions__token_hash" in result.stdout
    assert "ck_users__ck_users" not in result.stdout
    assert "ck_trucks__ck_trucks" not in result.stdout
    assert "ck_products__ck_products" not in result.stdout


def test_oc98_revision_chains_real_head():
    script = ScriptDirectory.from_config(Config("alembic.ini"))
    assert script.get_revision("20261021_0029").down_revision == "20261020_0028"


def test_trusted_devices_revision_extends_oc98():
    script = ScriptDirectory.from_config(Config("alembic.ini"))
    assert script.get_revision("20261021_0030").down_revision == "20261021_0029"


def test_g05c_offline_downgrade_preserves_guard_before_dropping_context() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "downgrade",
            "20261126_0045:20261115_0044",
            "--sql",
        ],
        cwd=BACKEND_ROOT,
        capture_output=True,
        check=True,
        text=True,
    )
    assert "GROUP BY user_id, request_key HAVING count(*) > 1" in result.stdout
    guard = result.stdout.index("G05-C downgrade refused")
    drop = result.stdout.index(
        "DROP CONSTRAINT fk_optimization_requests__organization_user"
    )
    assert guard < drop
    assert (
        "DROP CONSTRAINT ck_optimization_requests__bridge_legacy_only" in result.stdout
    )
    assert "DROP CONSTRAINT pk_optimization_requests" not in result.stdout
    assert "DROP COLUMN organization_id" in result.stdout
