#!/usr/bin/env bash
# Run against an existing local test database; never create infrastructure or credentials.
set -euo pipefail
cd "$(dirname "$0")/.."
: "${DATABASE_URL:?Informe a URL do banco local de homologação existente.}"
: "${SECRET_KEY:?Forneça SECRET_KEY pelo ambiente seguro.}"
: "${MFA_ENCRYPTION_KEY:?Forneça MFA_ENCRYPTION_KEY pelo ambiente seguro.}"
python3.12 - <<'PY'
import os
from urllib.parse import urlsplit
if urlsplit(os.environ['DATABASE_URL']).hostname not in {'127.0.0.1', 'localhost', '::1'}:
    raise SystemExit('Este launcher aceita somente o banco local de homologação.')
PY
export APP_ENV=local AI_PROVIDER=mock WHATSAPP_PROVIDER=mock
export VITE_API_URL=/api/v1 DEV_API_PROXY_TARGET=http://127.0.0.1:9010
export DEV_API_PROXY_ORIGIN=http://localhost:3000
export BACKEND_CORS_ORIGINS=http://localhost:3000,http://127.0.0.1:3000
(cd frontend && npm run build)
(cd backend && exec ../.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 9010) &
api_pid=$!
trap 'kill "$api_pid" 2>/dev/null || true' EXIT
# Use only the already installed, lockfile-pinned Vite; never fetch packages here.
(cd frontend && exec ./node_modules/.bin/vite preview --host 0.0.0.0 --port 3000 --strictPort)
