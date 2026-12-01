"""Real Chromium control plane → invitation → MFA → A/B operation → suspension."""

import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import uvicorn
from playwright.sync_api import expect, sync_playwright
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.core.security import hash_password
from app.database.session import get_db
from app.main import app
from app.modules.auth.models import AuthFactor
from app.modules.auth.totp import encrypt_secret, new_secret, totp_code
from app.modules.organizations.platform_owner_service import (
    PlatformOwnerBootstrapService,
)
from app.modules.users.models import User

ROOT = Path(__file__).resolve().parents[2]
URL = "http://127.0.0.1:3002"


def test_chromium_global_administration_and_company_boundary(
    postgres_engine, client, monkeypatch, tmp_path
):
    monkeypatch.setattr(settings, "platform_test_mode", True)
    factory = sessionmaker(
        bind=postgres_engine, autoflush=False, expire_on_commit=False
    )
    owner_email, admin_email = (
        f"browser-{uuid.uuid4()}@example.test" for _ in range(2)
    )
    owner_password, admin_password = (
        "T-" + secrets.token_urlsafe(24) + "!4" for _ in range(2)
    )
    owner_secret = new_secret()
    with factory() as db:
        owner = User(
            name="Proprietário fictício navegador",
            email=owner_email,
            password_hash=hash_password(owner_password),
            role="CHECKER",
            active=True,
        )
        db.add(owner)
        db.flush()
        db.add(
            AuthFactor(
                user_id=owner.id,
                enabled=True,
                encrypted_secret=encrypt_secret(
                    owner_secret, settings.mfa_encryption_key.get_secret_value()
                ),
            )
        )
        db.commit()
        PlatformOwnerBootstrapService(db).bootstrap(
            owner.id,
            "Homologação de navegador",
            operator_reference="browser-test",
            approval_reference="TEST-PLATFORM",
        )
    previous = dict(app.dependency_overrides)

    def browser_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = browser_db
    server = uvicorn.Server(
        uvicorn.Config(
            app, host="127.0.0.1", port=9012, log_level="warning", lifespan="off"
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    node = Path("/workspace/loadx-homolog/work/node-runtime/node_modules/node/bin/node")
    node_binary = str(node) if node.exists() else shutil.which("node")
    env = {
        **os.environ,
        "VITE_API_URL": "/api/v1",
        "DEV_API_PROXY_TARGET": "http://127.0.0.1:9012",
        "DEV_API_PROXY_ORIGIN": settings.backend_cors_origins[0],
    }
    log = (tmp_path / "frontend.log").open("w")
    frontend = subprocess.Popen(
        [
            node_binary,
            str(ROOT / "frontend/node_modules/vite/bin/vite.js"),
            "preview",
            "--host",
            "127.0.0.1",
            "--port",
            "3002",
            "--strictPort",
        ],
        cwd=ROOT / "frontend",
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    try:
        import urllib.request

        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                if (
                    server.started
                    and urllib.request.urlopen(URL, timeout=1).status == 200
                ):
                    break
            except OSError:
                time.sleep(0.1)
        assert server.started and frontend.poll() is None
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=shutil.which("chromium"),
                headless=True,
                args=["--no-sandbox"],
            )
            global_context = browser.new_context(
                viewport={"width": 1440, "height": 1000}
            )
            tenant_context = browser.new_context(
                viewport={"width": 1440, "height": 1000}
            )
            platform, tenant = global_context.new_page(), tenant_context.new_page()
            errors = []
            for page in (platform, tenant):
                page.on(
                    "response",
                    lambda response: (
                        errors.append(response.url)
                        if "/api/" in response.url and response.status >= 500
                        else None
                    ),
                )
            platform.goto(URL + "/platform")
            platform.get_by_label("E-mail").fill(owner_email)
            platform.get_by_label("Senha", exact=True).fill(owner_password)
            platform.get_by_label("Código de verificação ou recuperação").fill(
                totp_code(owner_secret, int(time.time()) // 30)
            )
            platform.get_by_role("button", name="Entrar no painel").click()
            platform.get_by_role("heading", name="Painel da plataforma").wait_for()
            assert global_context.request.get(URL + "/api/v1/customers").status == 401
            platform.get_by_role(
                "button", name="Empresas e acessos", exact=True
            ).click()
            reason = "Cadastro fictício autorizado para homologação"

            def confirm_action():
                dialog = platform.get_by_role("dialog")
                dialog.get_by_label("Justificativa", exact=True).fill(reason)
                dialog.get_by_role("button", name="Confirmar", exact=True).click()
                expect(dialog).to_have_count(0)
            for name in ("Navegador Aurora", "Navegador Boreal"):
                platform.get_by_role("button", name="Cadastrar empresa").click()
                platform.get_by_label("Razão social", exact=True).fill(name + " Testes")
                platform.get_by_label("Nome de exibição", exact=True).fill(name)
                platform.get_by_role(
                    "button", name="Salvar empresa", exact=True
                ).click()
                row = platform.get_by_role("row").filter(
                    has=platform.get_by_text(name, exact=True)
                )
                expect(row).to_be_visible()
                row.get_by_role("button", name="Acessos e convites").click()
                platform.get_by_label("E-mail do destinatário").fill(admin_email)
                platform.get_by_label(
                    "Justificativa para convites e alterações"
                ).fill(reason)
                with platform.expect_response(
                    lambda response: (
                        response.request.method == "POST"
                        and re.search(
                            r"/api/v1/platform/organizations/[^/]+/invitations$",
                            response.url,
                        )
                        is not None
                    )
                ) as issued:
                    platform.get_by_role("button", name="Emitir convite").click()
                assert issued.value.status == 201
                invitation_link = platform.get_by_label(
                    "Link de uso único"
                ).input_value()
                tenant.goto(invitation_link)
                tenant.get_by_label("Nome completo").fill(
                    "Administrador de homologação"
                )
                tenant.get_by_label("Senha atual ou nova").fill(admin_password)
                tenant.locator("form").get_by_role(
                    "button", name="Aceitar convite", exact=True
                ).click()
                expect(tenant.get_by_role("status")).to_contain_text("Vínculo aceito")
                assert tenant.url == URL + "/platform/convite"
                platform.get_by_role("button", name="Ocultar link").click()
                row.get_by_role("button", name="Ativar testes", exact=True).click()
                confirm_action()
                expect(row.locator(".platform-status")).to_have_text("Ativo")

            tenant.goto(URL + "/login")
            tenant.locator("#email").fill(admin_email)
            tenant.locator("#password").fill(admin_password)
            tenant.get_by_role("button", name="Entrar", exact=True).click()
            tenant.locator("#mfa-code").wait_for()
            with tenant.expect_response("**/api/v1/auth/mfa/setup") as setup:
                tenant.get_by_role("button", name="Preparar autenticador").click()
            secret = parse_qs(urlsplit(setup.value.json()["provisioning_uri"]).query)[
                "secret"
            ][0]
            tenant.locator("#mfa-code").fill(totp_code(secret, int(time.time()) // 30))
            tenant.get_by_role("button", name="Verificar e continuar").click()
            tenant.get_by_role("button", name="Guardei os códigos, continuar").click()
            tenant.wait_for_url("**/select-organization")

            def select_company(name):
                if not tenant.url.endswith("/select-organization"):
                    tenant.get_by_role(
                        "link", name=re.compile("Trocar empresa")
                    ).click()
                with tenant.expect_response(
                    "**/api/v1/auth/organizations/switch"
                ) as switched:
                    tenant.get_by_role("button", name=re.compile(name)).click()
                assert switched.value.status == 200
                tenant.wait_for_url(URL + "/")
                return switched.value.headers["x-csrf-token"]

            customer_ids = []
            for name in ("Navegador Aurora", "Navegador Boreal"):
                csrf = select_company(name)
                response = tenant_context.request.post(
                    URL + "/api/v1/customers",
                    headers={"X-CSRF-Token": csrf},
                    data={
                        "name": "Cliente exclusivo " + name,
                        "document": "52998224725",
                        "address": "Rua fictícia",
                        "city": "Curitiba",
                        "state": "PR",
                    },
                )
                assert response.status == 201, response.text()
                customer_ids.append(response.json()["id"])
                tenant.goto(URL + "/contacts")
                expect(
                    tenant.get_by_text("Cliente exclusivo " + name, exact=True)
                ).to_be_visible()
            expect(
                tenant.get_by_text("Cliente exclusivo Navegador Aurora", exact=True)
            ).to_have_count(0)
            assert (
                tenant_context.request.get(
                    URL + f"/api/v1/customers/{customer_ids[0]}"
                ).status
                == 404
            )
            assert (
                tenant_context.request.get(URL + "/api/v1/platform/dashboard").status
                == 401
            )
            assert tenant_context.request.get(URL + "/api/v1/audit").status == 403
            expect(
                tenant.get_by_role("link", name="Auditoria", exact=True)
            ).to_have_count(0)
            tenant.goto(URL + "/settings")
            expect(
                tenant.get_by_role("link", name="Integrações e Saúde", exact=True)
            ).to_have_count(0)
            expect(
                tenant.get_by_role("link", name="Fila de eventos", exact=True)
            ).to_have_count(0)
            expect(
                tenant.get_by_role("link", name="Autorizações de suporte", exact=True)
            ).to_be_visible()
            boreal = platform.get_by_role("row").filter(
                has=platform.get_by_text("Navegador Boreal", exact=True)
            )
            boreal.get_by_role("button", name="Suspender", exact=True).click()
            confirm_action()
            expect(boreal.locator(".platform-status")).to_have_text("Suspenso")
            assert tenant_context.request.get(URL + "/api/v1/auth/me").status == 401
            tenant.reload()
            tenant.get_by_role("button", name="Entrar", exact=True).wait_for()
            boreal.get_by_role("button", name="Ativar testes", exact=True).click()
            confirm_action()
            expect(boreal.locator(".platform-status")).to_have_text("Ativo")
            assert tenant_context.request.get(URL + "/api/v1/auth/me").status == 401
            platform.screenshot(
                path=str(tmp_path / "platform-organizations.png"), full_page=True
            )
            assert not errors, errors
            global_context.close()
            tenant_context.close()
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        frontend.terminate()
        try:
            frontend.wait(timeout=5)
        except subprocess.TimeoutExpired:
            frontend.kill()
            frontend.wait(timeout=5)
        log.close()
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)
