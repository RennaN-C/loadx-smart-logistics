"""Organization scope bound to a request's SQLAlchemy session, never to client headers."""

import uuid

from sqlalchemy import and_, event, or_
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria

from app.core.exceptions import ApiError
from app.database.base import Base
from app.modules.organizations.models import LEGACY_ORGANIZATION_ID

SCOPE_KEY = "loadx.organization_id"
# Memberships are identity/control-plane records: selection must see all the user's
# memberships. Operational access to them is explicitly checked by their owner.
IDENTITY_TABLES = {"organization_memberships", "organization_invitations"}


def organization_id_for(db: Session, explicit: uuid.UUID | None = None) -> uuid.UUID:
    bound = db.info.get(SCOPE_KEY)
    if bound is not None and explicit is not None and bound != explicit:
        raise ApiError(403, "AUTH_FORBIDDEN", "Organização incompatível com a sessão.")
    return bound or explicit or LEGACY_ORGANIZATION_ID


def scoped_models() -> tuple[type[Base], ...]:
    return tuple(
        mapper.class_
        for mapper in Base.registry.mappers
        if "organization_id" in mapper.columns
        and mapper.local_table.name not in IDENTITY_TABLES
    )


def bind_organization(db: Session, organization_id: uuid.UUID) -> None:
    if organization_id is None:
        raise ApiError(401, "AUTH_INVALID_TOKEN", "Sessão sem organização.")
    organization_id_for(db, organization_id)
    db.info[SCOPE_KEY] = organization_id
    for obj in tuple(db.identity_map.values()):
        if isinstance(obj, scoped_models()) and obj.organization_id != organization_id:
            db.expunge(obj)


@event.listens_for(Session, "do_orm_execute")
def restrict_organization(execute_state: ORMExecuteState) -> None:
    organization_id = execute_state.session.info.get(SCOPE_KEY)
    if organization_id is None:
        return
    for model in scoped_models():
        criterion = model.organization_id == organization_id
        if model.__tablename__ == "driver_document_types":
            from app.modules.drivers.models import CNH_TYPE_ID

            criterion = or_(
                criterion,
                and_(model.id == CNH_TYPE_ID, model.organization_id.is_(None)),
            )
        execute_state.statement = execute_state.statement.options(
            with_loader_criteria(model, criterion, include_aliases=True)
        )


@event.listens_for(Session, "before_flush")
def enforce_organization(db: Session, _context: object, _instances: object) -> None:
    organization_id = db.info.get(SCOPE_KEY)
    if organization_id is None:
        return
    models = scoped_models()
    for record in db.new | db.dirty | db.deleted:
        if not isinstance(record, models):
            continue
        if record.__tablename__ == "driver_document_types":
            from app.modules.drivers.models import CNH_TYPE_ID

            if record.id == CNH_TYPE_ID and record.organization_id is None:
                if organization_id != LEGACY_ORGANIZATION_ID:
                    raise ApiError(403, "AUTH_FORBIDDEN", "Catálogo global protegido.")
                continue
        if record in db.new and record.organization_id is None:
            record.organization_id = organization_id
        if record.organization_id != organization_id:
            raise ApiError(403, "AUTH_FORBIDDEN", "Registro de outra organização.")
