"""The local demo exercises current composite ownership keys and is repeatable."""

from app.modules.users.schemas import UserCreate
from app.modules.users.service import UserService
from scripts.seed_demo import seed_database


def test_demo_seed_builds_the_operational_flow_and_is_idempotent(session_factory):
    with session_factory() as db:
        UserService(db).create_user(
            UserCreate(
                name="Administrador fictício da demonstração",
                email="demo-seed@example.test",
                password="Demo-ficticia-seed!2026",
                role="ADMIN",
                active=True,
            )
        )
        expected = {
            "trucks": 8,
            "products": 12,
            "customers": 8,
            "drivers": 6,
            "orders": 24,
            "load_plans": 6,
            "trips": 4,
            "occurrences": 2,
        }
        assert seed_database(db) == expected
        assert seed_database(db) == expected
