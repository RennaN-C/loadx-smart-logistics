"""Chromium against real API/PostgreSQL: MFA, selection, A/B data and role changes."""

import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import uvicorn
from playwright.sync_api import sync_playwright
from sqlalchemy import delete, select, text
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.database.session import get_db
from app.database.tenancy import bind_organization
from app.main import app
from app.modules.auth.totp import totp_code
from app.modules.customers.models import Customer
from app.modules.deliveries.models import Trip
from app.modules.organizations.models import Organization
from scripts.provision_test_organizations import provision

ROOT = Path(__file__).resolve().parents[2]
URL = "http://127.0.0.1:3000"


def test_chromium_mfa_selection_switch_isolation_3d_and_contextual_role(
    postgres_engine, client, tmp_path
):
    factory = sessionmaker(
        bind=postgres_engine, autoflush=False, expire_on_commit=False
    )
    email = f"browser-{uuid.uuid4().hex}@example.test"
    # Test-only runtime credentials; the operator command uses getpass, not defaults.
    import secrets

    password = "T-" + secrets.token_urlsafe(24) + "!4"
    results = provision(
        factory,
        uuid.uuid4(),
        [("Browser A", email, password), ("Browser B", email, password)],
        seed=True,
    )
    organizations = [uuid.UUID(row["organization_id"]) for row in results]
    user_id = results[0]["user_id"]
    facts = []
    for org in organizations:
        with factory() as db:
            bind_organization(db, org)
            customer = db.scalar(
                select(Customer).order_by(
                    Customer.created_at.desc(), Customer.id.desc()
                )
            )
            facts.append(
                {
                    "customer": str(customer.id),
                    "name": customer.name,
                    "plan": str(db.scalar(select(Trip.load_plan_id))),
                }
            )
    previous = dict(app.dependency_overrides)

    def browser_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = browser_db
    server = uvicorn.Server(
        uvicorn.Config(
            app, host="127.0.0.1", port=9010, log_level="warning", lifespan="off"
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    node = ROOT / "work/node-runtime/node_modules/node/bin/node"
    node_binary = str(node) if node.exists() else shutil.which("node")
    env = {
        **os.environ,
        "VITE_API_URL": "/api/v1",
        "DEV_API_PROXY_TARGET": "http://127.0.0.1:9010",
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
            "3000",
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
                pass
            time.sleep(0.05)
        assert server.started and frontend.poll() is None
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=shutil.which("chromium"),
                headless=True,
                args=["--no-sandbox", "--enable-unsafe-swiftshader"],
            )
            context = browser.new_context(viewport={"width": 1440, "height": 1000})
            page = context.new_page()
            errors = []
            page.on(
                "response",
                lambda response: (
                    errors.append(response.url)
                    if "/api/" in response.url and response.status >= 500
                    else None
                ),
            )

            def login(code=None):
                page.goto(URL + "/login")
                page.locator("#email").fill(email)
                page.locator("#password").fill(password)
                page.get_by_role("button", name="Entrar", exact=True).click()
                page.locator("#mfa-code").wait_for()
                if code is None:
                    with page.expect_response("**/api/v1/auth/mfa/setup") as setup:
                        page.get_by_role(
                            "button", name="Preparar autenticador", exact=True
                        ).click()
                    secret = parse_qs(
                        urlparse(setup.value.json()["provisioning_uri"]).query
                    )["secret"][0]
                    code = totp_code(secret, int(time.time()) // 30)
                page.locator("#mfa-code").fill(code)
                with page.expect_response("**/api/v1/auth/mfa/verify") as verified:
                    page.get_by_role(
                        "button", name="Verificar e continuar", exact=True
                    ).click()
                assert verified.value.status == 200
                codes = verified.value.json()["recovery_codes"]
                if codes:
                    page.get_by_role(
                        "button", name="Guardei os códigos, continuar", exact=True
                    ).click()
                page.wait_for_url("**/select-organization")
                return codes

            def select_company(name):
                if not page.url.endswith("/select-organization"):
                    page.get_by_role("link", name=re.compile("Trocar empresa")).click()
                with page.expect_response(
                    "**/api/v1/auth/organizations/switch"
                ) as switched:
                    page.get_by_role("button", name=re.compile(name)).click()
                assert switched.value.status == 200
                page.wait_for_url(URL + "/")
                page.get_by_role("heading", name="Visão geral", exact=True).wait_for()
                return switched.value.headers["x-csrf-token"]

            recovery_codes = login()
            select_company("Browser A")
            first_cookie = next(
                cookie["value"]
                for cookie in context.cookies()
                if cookie["name"] == settings.session_cookie_name
            )
            assert next(
                cookie
                for cookie in context.cookies()
                if cookie["name"] == settings.session_cookie_name
            )["httpOnly"]
            page.goto(URL + "/contacts")
            page.get_by_text(facts[0]["name"], exact=True).first.wait_for()
            assert page.get_by_text(facts[1]["name"], exact=True).count() == 0
            page.evaluate(
                "sessionStorage.setItem('loadx:optimization-request:browser-test', 'old-company')"
            )
            select_company("Browser B")
            assert (
                page.evaluate(
                    "sessionStorage.getItem('loadx:optimization-request:browser-test')"
                )
                is None
            )
            second_cookie = next(
                cookie["value"]
                for cookie in context.cookies()
                if cookie["name"] == settings.session_cookie_name
            )
            assert first_cookie != second_cookie
            assert (
                context.request.get(
                    URL + "/api/v1/auth/me",
                    headers={
                        "Cookie": f"{settings.session_cookie_name}={first_cookie}"
                    },
                ).status
                == 401
            )
            for path in (
                "contacts",
                "products",
                "trucks",
                "orders",
                "planning",
                "loading-sessions",
                "trips",
                "deliveries",
                "notifications",
                "reports",
                "account",
                "audit",
                "agenda",
            ):
                page.goto(URL + "/" + path)
                page.get_by_role("heading", level=1).first.wait_for()
            page.goto(URL + "/contacts")
            page.get_by_text(facts[1]["name"], exact=True).first.wait_for()
            assert page.get_by_text(facts[0]["name"], exact=True).count() == 0
            assert (
                context.request.get(
                    URL + "/api/v1/customers/" + facts[0]["customer"]
                ).status
                == 404
            )
            with page.expect_response(
                "**/api/v1/load-plans/" + facts[0]["plan"]
            ) as denied:
                page.goto(URL + "/planning/" + facts[0]["plan"])
            assert denied.value.status == 404
            page.goto(URL + "/planning/" + facts[1]["plan"])
            page.locator("canvas").wait_for()
            webgl = page.locator("canvas").evaluate(
                "c=>{const gl=c.getContext('webgl2');return !!gl&&!gl.isContextLost()&&c.width>0}"
            )
            assert webgl
            report = context.request.get(
                URL + "/api/v1/reports/load-plans/" + facts[1]["plan"]
            )
            assert report.status == 200 and report.body().startswith(b"%PDF")
            assert (
                context.request.get(
                    URL + "/api/v1/reports/load-plans/" + facts[0]["plan"]
                ).status
                == 404
            )
            page.get_by_role("button", name="Conversar com Loxi", exact=True).click()
            page.get_by_label("Sua pergunta", exact=True).fill(
                "Explique este planejamento"
            )
            with page.expect_response("**/api/v1/assistant/messages") as answer:
                page.get_by_role("button", name="Enviar pergunta", exact=True).click()
            assert answer.value.status == 200 and "Browser A" not in answer.value.text()
            page.screenshot(path=str(tmp_path / "company-b.png"))
            # Preserve last-admin protection while changing this identity's B role.
            csrf = context.request.get(URL + "/api/v1/auth/me").headers["x-csrf-token"]
            headers = {"X-CSRF-Token": csrf}
            backup = context.request.post(
                URL + "/api/v1/users",
                headers=headers,
                data={
                    "name": "Reserva B fictício",
                    "email": f"backup-{uuid.uuid4().hex}@example.test",
                    "password": "T-" + secrets.token_urlsafe(24) + "!4",
                    "role": "ADMIN",
                    "active": True,
                },
            )
            assert backup.status == 201, backup.text()
            changed = context.request.patch(
                URL + "/api/v1/users/" + user_id,
                headers=headers,
                data={"role": "CHECKER"},
            )
            assert changed.status == 200
            page.goto(URL + "/")
            page.wait_for_url("**/login")
            login(recovery_codes[0])
            select_company("Browser B")
            account = context.request.get(URL + "/api/v1/auth/me").json()
            assert account["role"] == "CHECKER"
            assert context.request.get(URL + "/api/v1/users").status == 403
            assert context.request.get(URL + "/api/v1/trucks").status == 200
            assert (
                page.get_by_role("link", name="Configurações", exact=True).count() == 0
            )
            select_company("Browser A")
            assert (
                context.request.get(URL + "/api/v1/auth/me").json()["role"] == "ADMIN"
            )
            assert (
                context.request.get(URL + "/api/v1/users/" + backup.json()["id"]).status
                == 404
            )
            assert errors == []
            browser.close()
    finally:
        frontend.terminate()
        frontend.wait(timeout=10)
        log.close()
        server.should_exit = True
        thread.join(timeout=10)
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)
        # The fixture validates loadx_test on PostgreSQL 16, never an application DB.
        with postgres_engine.begin() as connection:
            connection.execute(
                text("TRUNCATE customers, products, trucks, drivers, users CASCADE")
            )
            connection.execute(
                delete(Organization).where(Organization.id.in_(organizations))
            )
