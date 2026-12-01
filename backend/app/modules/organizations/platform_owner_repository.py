"""Persistence for the global, single-use platform-owner grant."""

import hashlib
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.organizations.models import PlatformOwnerGrant

BOOTSTRAP_LOCK_ID = int.from_bytes(
    hashlib.sha256(b"loadx:platform-owner:bootstrap:v1").digest()[:8], signed=True
)


class PlatformOwnerRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def try_lock_bootstrap(self) -> bool:
        # Lock exists before the singleton row does; FOR UPDATE on no row cannot
        # serialize two first grants. Transaction completion releases this lock.
        return bool(
            self.db.scalar(select(func.pg_try_advisory_xact_lock(BOOTSTRAP_LOCK_ID)))
        )

    def list_grants_for_update(self) -> list[PlatformOwnerGrant]:
        # Inspect all rows so an unexpected historical shape fails closed.
        return list(
            self.db.scalars(
                select(PlatformOwnerGrant)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )

    def add_initial_grant(self, user_id: uuid.UUID, reason: str) -> PlatformOwnerGrant:
        grant = PlatformOwnerGrant(
            id=1, user_id=user_id, granted_by_user_id=None, reason=reason
        )
        self.db.add(grant)
        self.db.flush()
        self.db.refresh(grant)
        return grant
