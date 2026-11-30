"""Initial grant is provisioned only inside the dedicated PostgreSQL test DB."""

import json
import logging
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import delete, func, select

from app.core.config import settings
from app.modules.auth.models import AuthFactor
from app.modules.auth.totp import encrypt_secret
from app.modules.organizations.models import OrganizationMembership, PlatformOwnerGrant
from app.modules.organizations.platform_owner_bootstrap import run_bootstrap
from app.modules.organizations.platform_owner_repository import PlatformOwnerRepository
from app.modules.organizations.platform_owner_service import (
    PlatformOwnerBootstrapError,
    PlatformOwnerBootstrapService,
)
from app.modules.users.models import User


def _account(db, *, active=True, mfa=True):
    user = User(
        name="Proprietário fictício",
        email=f"{uuid.uuid4().hex}@example.test",
        password_hash="fixture-only",
        role="CHECKER",
        active=active,
    )
    db.add(user)
    db.flush()
    if mfa is not None:
        secret = (
            encrypt_secret(
                "JBSWY3DPEHPK3PXP", settings.mfa_encryption_key.get_secret_value()
            )
            if mfa
            else None
        )
        db.add(AuthFactor(user_id=user.id, enabled=mfa, encrypted_secret=secret))
        db.flush()
    return user


def _bootstrap(db, user_id, reason="Motivo fictício reservado"):
    return PlatformOwnerBootstrapService(db).bootstrap(
        user_id,
        reason,
        operator_reference="operator-local-01",
        approval_reference="CHANGE-TEST-01",
    )


def test_command_provisions_singleton_without_operational_membership_or_privilege(
    session_factory, caplog
):
    with session_factory() as db:
        user = _account(db)
        db.commit()
        user_id = user.id
    output = []
    with caplog.at_level(logging.INFO, logger="loadx.security"):
        assert (
            run_bootstrap(
                [
                    "--user-id",
                    str(user_id),
                    "--reason",
                    "Motivo fictício reservado",
                    "--operator-reference",
                    "operator-local-01",
                    "--approval-reference",
                    "CHANGE-TEST-01",
                ],
                session_factory=session_factory,
                write=output.append,
            )
            == 0
        )
    with session_factory() as db:
        grant = db.get(PlatformOwnerGrant, 1)
        assert grant.user_id == user_id
        assert grant.reason == "Motivo fictício reservado"
        assert grant.granted_by_user_id is None
        assert grant.granted_at.tzinfo is not None
        assert db.get(User, user_id).role == "CHECKER"
        assert (
            db.scalar(
                select(func.count())
                .select_from(OrganizationMembership)
                .where(OrganizationMembership.user_id == user_id)
            )
            == 0
        )
    events = [
        json.loads(record.message)
        for record in caplog.records
        if record.name == "loadx.security"
    ]
    assert [event["event"] for event in events] == [
        "PLATFORM_OWNER_BOOTSTRAP_ATTEMPTED",
        "PLATFORM_OWNER_BOOTSTRAP_COMPLETED",
    ]
    assert events[0]["operation_id"] == events[1]["operation_id"]
    assert events[1]["operator_reference"] == "operator-local-01"
    assert events[1]["approval_reference"] == "CHANGE-TEST-01"
    assert "Motivo fictício reservado" not in caplog.text
    assert "fixture-only" not in caplog.text
    assert user.email not in caplog.text
    assert "Motivo fictício reservado" not in " ".join(output)


@pytest.mark.parametrize(
    "state", ["missing", "inactive", "mfa_disabled", "mfa_missing"]
)
def test_bootstrap_refuses_ineligible_identity_without_grant(session_factory, state):
    with session_factory() as db:
        if state == "missing":
            user_id = uuid.uuid4()
        else:
            user_id = _account(
                db,
                active=state != "inactive",
                mfa=None if state == "mfa_missing" else state != "mfa_disabled",
            ).id
        db.commit()
        with pytest.raises(PlatformOwnerBootstrapError, match="USER_NOT_ELIGIBLE"):
            _bootstrap(db, user_id)
        assert db.scalar(select(func.count()).select_from(PlatformOwnerGrant)) == 0


def test_repeat_refuses_grant_and_preserves_original_reason_time_and_target(
    session_factory,
):
    with session_factory() as db:
        first = _account(db)
        second = _account(db)
        db.commit()
        grant = _bootstrap(db, first.id)
        original = (
            grant.user_id,
            grant.reason,
            grant.granted_at,
            grant.granted_by_user_id,
        )
        with pytest.raises(PlatformOwnerBootstrapError, match="GRANT_ALREADY_EXISTS"):
            _bootstrap(db, second.id, "Não deve substituir")
        db.refresh(grant)
        assert (
            grant.user_id,
            grant.reason,
            grant.granted_at,
            grant.granted_by_user_id,
        ) == original
        assert db.scalar(select(func.count()).select_from(PlatformOwnerGrant)) == 1


def test_failed_persistence_rolls_back_and_does_not_log_completion(
    session_factory, monkeypatch, caplog
):
    with session_factory() as db:
        user = _account(db)
        db.commit()
        original_add = PlatformOwnerRepository.add_initial_grant

        def fail_after_insert(repository, user_id, reason):
            original_add(repository, user_id, reason)
            raise RuntimeError("synthetic-write-failure")

        monkeypatch.setattr(
            PlatformOwnerRepository, "add_initial_grant", fail_after_insert
        )
        with (
            caplog.at_level(logging.INFO, logger="loadx.security"),
            pytest.raises(RuntimeError),
        ):
            _bootstrap(db, user.id)
        assert db.scalar(select(func.count()).select_from(PlatformOwnerGrant)) == 0
        assert "PLATFORM_OWNER_BOOTSTRAP_COMPLETED" not in caplog.text
        assert "synthetic-write-failure" not in caplog.text
        assert "PERSISTENCE_FAILED" in caplog.text


def test_concurrent_first_bootstraps_create_exactly_one_grant(
    committed_session_factory, monkeypatch
):
    factory = committed_session_factory
    with factory() as db:
        first, second = _account(db), _account(db)
        ids = [first.id, second.id]
        db.commit()
    entered, release = threading.Event(), threading.Event()
    original_add = PlatformOwnerRepository.add_initial_grant

    def pause_first(repository, user_id, reason):
        if user_id == ids[0]:
            entered.set()
            assert release.wait(10), "bootstrap test barrier timed out"
        return original_add(repository, user_id, reason)

    monkeypatch.setattr(PlatformOwnerRepository, "add_initial_grant", pause_first)

    def provision(user_id):
        with factory() as db:
            try:
                return str(_bootstrap(db, user_id).user_id)
            except PlatformOwnerBootstrapError as error:
                return error.code

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first_task = pool.submit(provision, ids[0])
            try:
                assert entered.wait(10), "first bootstrap did not acquire its lock"
                second_task = pool.submit(provision, ids[1])
                assert second_task.result(timeout=10) == "BOOTSTRAP_IN_PROGRESS"
            finally:
                release.set()
            assert first_task.result(timeout=10) == str(ids[0])
        with factory() as db:
            assert db.scalar(select(func.count()).select_from(PlatformOwnerGrant)) == 1
            assert db.get(PlatformOwnerGrant, 1).user_id == ids[0]
    finally:
        release.set()
        with factory() as db:
            db.execute(
                delete(PlatformOwnerGrant).where(PlatformOwnerGrant.user_id.in_(ids))
            )
            db.execute(delete(User).where(User.id.in_(ids)))
            db.commit()
