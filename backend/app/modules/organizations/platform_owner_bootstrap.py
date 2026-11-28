"""Restricted, single-use administrative command. Never called at startup."""

import argparse
import uuid
from collections.abc import Callable, Sequence

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.observability import configure_observability
from app.database.session import SessionLocal
from app.modules.organizations.platform_owner_service import (
    PlatformOwnerBootstrapError,
    PlatformOwnerBootstrapService,
)


def _uuid(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError:
        raise argparse.ArgumentTypeError("UUID inválido.") from None


def run_bootstrap(
    arguments: Sequence[str] | None = None,
    *,
    session_factory: Callable[[], Session] = SessionLocal,
    write: Callable[[str], None] = print,
) -> int:
    parser = argparse.ArgumentParser(
        description="Concessão inicial autorizada do proprietário LoadX."
    )
    parser.add_argument("--user-id", required=True, type=_uuid)
    parser.add_argument("--reason", required=True)
    parser.add_argument("--operator-reference", required=True)
    parser.add_argument("--approval-reference", required=True)
    options = parser.parse_args(arguments)
    configure_observability(settings.operational_log_level)
    try:
        with session_factory() as db:
            PlatformOwnerBootstrapService(db).bootstrap(
                options.user_id,
                options.reason,
                operator_reference=options.operator_reference,
                approval_reference=options.approval_reference,
            )
    except PlatformOwnerBootstrapError as error:
        write(f"Concessão recusada: {error.code}.")
        return 1
    except SQLAlchemyError:
        write(
            "Concessão não confirmada por falha de persistência; conferir o registro antes de repetir."
        )
        return 1
    write(
        "Concessão inicial registrada. Acesso operacional depende de membership e permissões próprias."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(run_bootstrap())
