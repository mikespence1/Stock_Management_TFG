#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
[[ -f .env.deploy ]] || { printf '%s\n' 'Deploy the application first.' >&2; exit 1; }
exec docker compose --env-file .env.deploy --project-name thrift-for-good exec app python -m backend.manage_staff reset
