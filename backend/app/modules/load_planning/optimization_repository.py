"""Session-scoped exclusion for long CPU-only calculations.

Transaction-scoped locks held the PostgreSQL transaction open for minutes,
causing connections to expire under idle-in-transaction settings. Advisory
session locks survive COMMIT but must always be explicitly released.
"""

import hashlib
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import func, select
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from app.modules.load_planning.distribution_models import OptimizationRequest
from app.modules.organizations.models import LEGACY_ORGANIZATION_ID


def _lock_id(identity: bytes) -> int:
    return int.from_bytes(hashlib.sha256(identity).digest()[:8], "big", signed=True)


class OptimizationRepository:
    def __init__(self, db: Session, organization_id: uuid.UUID) -> None:
        self.db = db
        self.organization_id = organization_id

    @contextmanager
    def session_lock(self, actor: uuid.UUID, key: uuid.UUID) -> Iterator[bool]:
        """Exclude concurrent requests without holding a database transaction.

        The reserved connection has an advisory *session* lock, and its
        acquisition transaction is committed before the CPU-intensive work.
        Explicit unlock runs even after failure; invalidation closes a broken
        connection to prevent leaked session locks in the connection pool.
        """
        scoped_id = _lock_id(
            b"optimize:v2:" + self.organization_id.bytes + actor.bytes + key.bytes
        )
        lock_ids = [scoped_id]
        if self.organization_id == LEGACY_ORGANIZATION_ID:
            legacy_id = _lock_id(b"optimize:v1:" + actor.bytes + key.bytes)
            # Both locks are reserved on this same physical connection.
            # Old instances only contend on v1. New instances also respect v2.
            if legacy_id != scoped_id:
                lock_ids.insert(0, legacy_id)
        bind = self.db.get_bind()
        engine = bind.engine if isinstance(bind, Connection) else bind
        with engine.connect() as connection:
            acquired_ids: list[int] = []
            try:
                for lock_id in lock_ids:
                    if not connection.scalar(
                        select(func.pg_try_advisory_lock(lock_id))
                    ):
                        break
                    acquired_ids.append(lock_id)
                connection.commit()
            except BaseException:
                connection.invalidate()
                raise
            try:
                yield len(acquired_ids) == len(lock_ids)
            finally:
                if acquired_ids:
                    try:
                        for lock_id in reversed(acquired_ids):
                            if not connection.scalar(
                                select(func.pg_advisory_unlock(lock_id))
                            ):
                                raise RuntimeError(
                                    "Optimization lock was not held by the connection"
                                )
                        connection.commit()
                    except BaseException:
                        connection.invalidate()
                        raise

    def get(self, actor: uuid.UUID, key: uuid.UUID) -> OptimizationRequest | None:
        return self.db.scalar(
            select(OptimizationRequest).where(
                OptimizationRequest.organization_id == self.organization_id,
                OptimizationRequest.user_id == actor,
                OptimizationRequest.request_key == key,
            )
        )

    def add(self, request: OptimizationRequest) -> None:
        if request.organization_id != self.organization_id:
            raise ValueError("Optimization request belongs to a different organization")
        self.db.add(request)
