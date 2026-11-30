"""Explicit, password-prompted provisioning for an already configured TEST database."""

import argparse
import json
import os
import uuid
from collections.abc import Callable, Sequence
from getpass import getpass
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.security import hash_password, verify_password
from app.database.tenancy import bind_organization
from app.modules.auth.sessions import AuthSessionService
from app.modules.company_profile.schemas import CompanyProfileInput
from app.modules.organizations.models import Organization, OrganizationMembership
from app.modules.status_history.schemas import AuditEventCreate
from app.modules.status_history.service import AuditService
from app.modules.users.models import User
from app.modules.users.schemas import UserCreate
from scripts.seed_demo import seed_database


def provision(
    factory: Callable[[], Session],
    run_id: uuid.UUID,
    companies: Sequence[tuple[str, str, str]],
    *,
    seed: bool = False,
    allow_existing_identity: bool = False,
) -> list[dict[str, Any]]:
    """Create identities/memberships atomically; domain seeds are safely repeatable."""
    results = []
    with factory() as db:
        # Serialize only this provisioning run, without a platform owner/billing grant.
        from sqlalchemy import text

        lock_id = int.from_bytes(run_id.bytes[:8], "big", signed=True)
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock_id})
        for index, (name, email, password) in enumerate(companies):
            profile = CompanyProfileInput(legal_name=name, display_name=name)
            identity = uuid.uuid5(run_id, f"loadx:test-organization:{index}")
            org = db.get(Organization, identity)
            if org is None:
                org = Organization(id=identity, **profile.model_dump(), status="ACTIVE")
                db.add(org)
                db.flush()
            elif org.is_legacy or org.status != "ACTIVE" or org.display_name != name:
                raise ValueError(
                    "A organização existente não corresponde a esta execução de teste."
                )
            email = email.strip().lower()
            if not email.endswith(".test"):
                raise ValueError("Use contas fictícias com domínio .test.")
            user = db.scalar(select(User).where(User.email == email))
            created = user is None
            if created:
                data = UserCreate(
                    name=f"Administrador de teste {name}"[:120],
                    email=email,
                    password=password,
                    role="ADMIN",
                    active=True,
                )
                user = User(
                    **data.model_dump(exclude={"password"}),
                    password_hash=hash_password(password),
                )
                db.add(user)
                db.flush()
            elif not user.active or not verify_password(password, user.password_hash):
                raise ValueError("Identidade inativa ou senha atual inválida.")
            membership = db.scalar(
                select(OrganizationMembership)
                .where(
                    OrganizationMembership.organization_id == identity,
                    OrganizationMembership.user_id == user.id,
                )
                .with_for_update()
            )
            if membership is None:
                other = db.scalar(
                    select(OrganizationMembership.id)
                    .where(
                        OrganizationMembership.user_id == user.id,
                        OrganizationMembership.organization_id.not_in(
                            [
                                uuid.uuid5(run_id, f"loadx:test-organization:{i}")
                                for i in range(len(companies))
                            ]
                        ),
                    )
                    .limit(1)
                )
                if other is not None and not allow_existing_identity:
                    raise ValueError(
                        "Conta já vinculada fora desta homologação; use uma conta fictícia nova ou autorize explicitamente a identidade existente."
                    )
                db.add(
                    OrganizationMembership(
                        organization_id=identity,
                        user_id=user.id,
                        role="ADMIN",
                        status="ACTIVE",
                    )
                )
                db.flush()
                AuthSessionService(db).stage_revoke_all_for_user(user.id)
                AuditService(db, identity).stage_administrative_event(
                    AuditEventCreate(
                        event_type="USER_CREATED" if created else "USER_UPDATED",
                        entity_type="USER",
                        entity_id=user.id,
                        actor_id=user.id,
                        changed_fields=["role", "active"],
                    )
                )
            elif membership.role != "ADMIN" or membership.status != "ACTIVE":
                raise ValueError(
                    "O vínculo existente foi alterado; o procedimento não restaura privilégios automaticamente."
                )
            results.append(
                {
                    "organization_id": str(identity),
                    "display_name": name,
                    "user_id": str(user.id),
                }
            )
        db.commit()
    if seed:
        for result in results:
            with factory() as db:
                bind_organization(db, uuid.UUID(result["organization_id"]))
                result["totals"] = seed_database(
                    db, prefix=result["display_name"] + " "
                )
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run-id",
        type=uuid.UUID,
        required=True,
        help="UUID exclusivo; reutilize-o para repetir o mesmo cadastro",
    )
    parser.add_argument("--expected-host", required=True)
    parser.add_argument("--expected-database", required=True)
    parser.add_argument("--organization-a", required=True)
    parser.add_argument("--organization-b", required=True)
    parser.add_argument("--email-a", required=True)
    parser.add_argument(
        "--email-b",
        required=True,
        help="Repita email-a para testar o seletor com uma única identidade",
    )
    parser.add_argument("--seed-demo", action="store_true")
    parser.add_argument("--allow-existing-identity", action="store_true")
    args = parser.parse_args()
    if os.getenv("LOADX_TEST_PROVISIONING") != "1":
        parser.error(
            "Defina LOADX_TEST_PROVISIONING=1 somente no ambiente exclusivo de testes."
        )
    from app.core.config import settings
    from app.database.session import SessionLocal

    target = make_url(settings.database_url)
    if target.host != args.expected_host or target.database != args.expected_database:
        parser.error(
            "O destino configurado não corresponde ao host/banco esperados; nenhuma alteração executada."
        )
    if args.organization_a == args.organization_b:
        parser.error("Use nomes distintos para as duas empresas.")
    passwords = {}
    companies = []
    for name, email in (
        (args.organization_a, args.email_a),
        (args.organization_b, args.email_b),
    ):
        email = email.strip().lower()
        if email not in passwords:
            password = getpass(f"Senha nova/atual de {email}: ")
            if password != getpass("Confirme a senha: "):
                parser.error("As senhas não coincidem; nenhuma alteração executada.")
            passwords[email] = password
        companies.append((name, email, passwords[email]))
    from pydantic import ValidationError
    from sqlalchemy.exc import SQLAlchemyError

    try:
        result = provision(
            SessionLocal,
            args.run_id,
            companies,
            seed=args.seed_demo,
            allow_existing_identity=args.allow_existing_identity,
        )
    except ValidationError as error:
        fields = ", ".join(
            sorted({".".join(map(str, item["loc"])) for item in error.errors()})
        )
        parser.error(f"Revise os campos: {fields}. Senhas não são exibidas.")
    except ValueError as error:
        parser.error(str(error))
    except SQLAlchemyError:
        parser.error(
            "Falha de persistência no banco de testes. O cadastro pode ser repetido com o mesmo run-id após corrigir a causa; nenhum segredo foi exibido."
        )
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
