#!/usr/bin/env bash
# Local synthetic demo only. Organization B is NOT enabled by this launcher.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p work

# Never inherit a remote application database or integration credentials.
export APP_ENV=local
export DATABASE_URL=postgresql+psycopg://loadx_demo:demo_local_only@127.0.0.1:55433/loadx
export SECRET_KEY=homologacao-local-ficticia-chave-32-caracteres
export AI_PROVIDER=mock WHATSAPP_PROVIDER=mock
export GROQ_API_KEY='' INBOUND_WEBHOOK_ENABLED=false PASSWORD_RECOVERY_PROVIDER=none
export BACKEND_CORS_ORIGINS=http://localhost:3000,http://127.0.0.1:3000
export MFA_ENCRYPTION_KEY=dGVzdC1rZXktZm9yLW9jOTgtb25seS0wMDAwMDAwMDA=
export OPERATIONAL_REQUEST_LOGS=false
export VITE_API_URL=/api/v1 DEV_API_PROXY_ORIGIN=http://localhost:3000

python3.12 - <<'PY'
import socket
for port in (9010, 3000):
    with socket.socket() as listener:
        try:
            listener.bind(('0.0.0.0', port))
        except OSError:
            raise SystemExit(f'Porta {port} ocupada. Encerre apenas sua instância anterior da homologação.')
PY

if ! docker container inspect loadx-homolog-demo >/dev/null 2>&1; then
  docker run -d --name loadx-homolog-demo \
    -e POSTGRES_USER=loadx_demo -e POSTGRES_PASSWORD=demo_local_only -e POSTGRES_DB=loadx \
    -p 127.0.0.1:55433:5432 --tmpfs /var/lib/postgresql/data postgres:16 >/dev/null
else
  docker start loadx-homolog-demo >/dev/null
fi
for attempt in {1..30}; do
  if docker exec loadx-homolog-demo pg_isready -U loadx_demo -d loadx >/dev/null; then break; fi
  sleep 1
done

if [[ ! -x .venv/bin/python ]]; then uv venv --seed --python 3.12 .venv; fi
uv pip install --python .venv/bin/python -r backend/requirements-dev.lock.txt
(
  cd backend
  ../.venv/bin/python -m alembic upgrade head
  ../.venv/bin/python - <<'PY'
from app.database.session import SessionLocal
from app.modules.auth.service import AuthService
from scripts.seed_demo import seed_database
with SessionLocal() as db:
    auth = AuthService(db)
    if not auth.user_service.has_users():
        auth.bootstrap_first_admin('Administrador A Fictício', 'admin.a@example.test', 'Demo-A-Ficticia!2026')
    print(seed_database(db))
PY
)
if [[ ! -x work/node-runtime/node_modules/node/bin/node ]]; then
  npm install --prefix work/node-runtime --no-audit --no-fund node@22.23.1
fi
export PATH="$PWD/work/node-runtime/node_modules/node/bin:$PATH"
(cd frontend && npm ci && npm run build)
(
  cd backend
  exec ../.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 9010
) >work/demo-api.log 2>&1 &
api_pid=$!
trap 'kill "$api_pid" 2>/dev/null || true' EXIT
printf '%s\n' 'Demonstração local na porta 3000. Admin fictício: admin.a@example.test / Demo-A-Ficticia!2026' \
  'MFA obrigatório preservado: configure o autenticador no primeiro acesso.' \
  'HOMOLOGAÇÃO PARCIAL: empresa B permanece bloqueada. Nenhuma liberação multiempresa.'
(cd frontend && DEV_API_PROXY_TARGET=http://127.0.0.1:9010 npm exec vite -- preview --host 0.0.0.0 --port 3000 --strictPort)
