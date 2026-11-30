"""Opt-in mixed-version rehearsal with two real HTTP server processes."""

import os
import socket
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import httpx2 as httpx
import pytest
from sqlalchemy import func, select

from app.modules.load_planning.distribution_models import (
    LoadDistribution,
    OptimizationRequest,
)
from tests.integration.test_load_planning_api import (
    create_authenticated_user,
    seed_planning_scenario,
)

BACKEND = Path(__file__).resolve().parents[2]
PEER_CHECKOUT = os.getenv("LOADX_G05C_PEER_BACKEND")
ROOT = "/api/v1/load-distributions"
pytestmark = pytest.mark.skipif(
    not PEER_CHECKOUT, reason="Requires a separate backend checkout for rolling deploy"
)

# The barrier changes timing only. The normal HTTP handler, physical optimizer,
# database transactions, advisory locks and response mapping still execute.
_SERVER = """
import sys, time
from pathlib import Path
import uvicorn
from app.modules.load_planning import distribution_service

directory = Path(sys.argv[1])
original = distribution_service.optimize_multi_truck

def paused_before_packing(*args, **kwargs):
    arm = directory / 'arm'
    if arm.exists():
        arm.unlink()
        (directory / 'entered').touch()
        deadline = time.monotonic() + 20
        while not (directory / 'release').exists():
            if time.monotonic() > deadline:
                raise TimeoutError('rolling process test barrier expired')
            time.sleep(0.01)
        if (directory / 'abort').exists():
            raise TimeoutError('rolling process test interrupted before persistence')
    return original(*args, **kwargs)

distribution_service.optimize_multi_truck = paused_before_packing
uvicorn.run('app.main:app', host='127.0.0.1', port=int(sys.argv[2]), log_level='critical')
"""


def _wait_for(predicate, *, wait_seconds=15):
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.025)
    pytest.fail("Rolling deploy process or barrier did not become ready")


@contextmanager
def _live_api(backend, gate):
    assert backend.joinpath("app/main.py").is_file()
    gate.mkdir()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = os.environ.copy()
    env["DATABASE_URL"] = env["TEST_DATABASE_URL"]
    env.pop("PYTHONPATH", None)
    with (
        gate.joinpath("server.log").open("wb") as log,
        subprocess.Popen(
            [sys.executable, "-c", _SERVER, str(gate), str(port)],
            cwd=backend,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        ) as process,
    ):
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=25) as api:

                def ready():
                    if process.poll() is not None:
                        pytest.fail("Rolling deploy API exited during startup")
                    try:
                        return api.get("/health", timeout=0.4).status_code == 200
                    except httpx.TransportError:
                        return False

                _wait_for(ready)
                yield api
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def _counts(factory):
    with factory() as db:
        return (
            db.scalar(select(func.count()).select_from(LoadDistribution)),
            db.scalar(select(func.count()).select_from(OptimizationRequest)),
        )


@pytest.mark.parametrize("holder", ["peer", "current"])
@pytest.mark.parametrize("abort", [False, True])
def test_mixed_processes_share_idempotency_and_release_locks(
    committed_session_factory, tmp_path, holder, abort
):
    factory = committed_session_factory
    actor = create_authenticated_user(factory, "LOGISTICS_MANAGER")
    scenario = seed_planning_scenario(factory, quantity=3, truck_width_cm=30)
    key = str(uuid.uuid4())
    data = {"order_ids": [str(scenario.order_id)]}
    headers = {
        **actor.headers,
        "Origin": "http://localhost:5173",
        "Idempotency-Key": key,
    }
    recover_path = f"{ROOT}/optimization-requests/{key}"
    before = _counts(factory)
    with (
        _live_api(Path(PEER_CHECKOUT), tmp_path / "peer") as peer,
        _live_api(BACKEND, tmp_path / "current") as current,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        assert current.get("/ready").status_code == 200
        assert peer.get("/ready").status_code == 503
        primary, contender = (peer, current) if holder == "peer" else (current, peer)
        gate = tmp_path / holder
        (gate / "arm").touch()
        if abort:
            (gate / "abort").touch()
        submitted = pool.submit(
            primary.post, f"{ROOT}/optimize", json=data, headers=headers
        )
        try:
            _wait_for((gate / "entered").exists)
            conflict = contender.post(f"{ROOT}/optimize", json=data, headers=headers)
            assert conflict.status_code == 409, conflict.text
            assert conflict.json()["code"] == "OPTIMIZATION_IN_PROGRESS"
            busy = contender.get(recover_path, headers=headers)
            assert busy.status_code == 409
            assert _counts(factory) == before
        finally:
            (gate / "release").touch()

        result = submitted.result(timeout=22)
        if abort:
            assert result.status_code == 500
            assert _counts(factory) == before
            assert contender.get(recover_path, headers=headers).status_code == 404
            result = contender.post(f"{ROOT}/optimize", json=data, headers=headers)

        assert result.status_code == 201, result.text
        distribution = result.json()
        assert distribution["volume_count"] == 3
        for api in (current, peer):
            recovered = api.get(recover_path, headers=headers)
            assert recovered.status_code == 200, recovered.text
            assert recovered.json() == distribution
            replay = api.post(f"{ROOT}/optimize", json=data, headers=headers)
            assert replay.status_code == 201, replay.text
            assert replay.json() == distribution
        assert _counts(factory) == (before[0] + 1, before[1] + 1)

        # The optional idempotency header remains optional in both versions.
        keyless = {
            name: value for name, value in headers.items() if name != "Idempotency-Key"
        }
        for api in (peer, current):
            fresh = seed_planning_scenario(factory, quantity=1)
            response = api.post(
                f"{ROOT}/optimize",
                headers=keyless,
                json={"order_ids": [str(fresh.order_id)]},
            )
            assert response.status_code == 201, response.text
        assert _counts(factory) == (before[0] + 3, before[1] + 1)
