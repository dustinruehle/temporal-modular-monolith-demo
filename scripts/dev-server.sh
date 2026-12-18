#!/usr/bin/env bash
# Local Temporal dev server with the four domain Namespaces.
# Ports default to 7273 (gRPC) and 8273 (Web UI) so a server on 7233 keeps running.
set -euo pipefail
cd "$(dirname "$0")/.."
PORT="${TEMPORAL_PORT:-7273}"
UI_PORT="${TEMPORAL_UI_PORT:-8273}"
mkdir -p run
if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Port $PORT is already in use. Set TEMPORAL_PORT to another port." >&2
  exit 1
fi
exec temporal server start-dev \
  --port "$PORT" --ui-port "$UI_PORT" \
  --db-filename run/temporal.db \
  --namespace journeys --namespace profile --namespace offers --namespace activation \
  --log-level warn
