#!/usr/bin/env bash
# Starts the factory on this machine (no Docker, no Tailscale): the backend and the web app.
#   ./scripts/dev-start.sh local.env        Stop with Ctrl-C.
set -euo pipefail
cd "$(dirname "$0")/.."
ENV_FILE="${1:-local.env}"
[ -f "$ENV_FILE" ] || { echo "No $ENV_FILE. Copy local.env.example to local.env and fill it in."; exit 1; }
case "$ENV_FILE" in /*) ;; *) ENV_FILE="./$ENV_FILE" ;; esac
# Read KEY=VALUE lines (values may contain spaces; a trailing " # comment" is ignored). Not sourced as shell code.
while IFS= read -r line || [ -n "$line" ]; do
  case "$line" in ''|'#'*) continue ;; esac
  key="${line%%=*}"; val="${line#*=}"
  val="$(printf '%s' "$val" | sed -E 's/[[:space:]]+#.*$//; s/[[:space:]]+$//')"
  export "$key=$val"
done < "$ENV_FILE"
BACKEND_PORT="${BACKEND_PORT:-8000}"; WEB_PORT="${WEB_PORT:-3000}"
mkdir -p "$(dirname "$FACTORY_DATABASE_PATH")" "$FACTORY_WORKSPACES_DIR"

echo "Checking the agent server at $FACTORY_AGENT_SERVER_URL ..."
curl -fsS -m 5 "$FACTORY_AGENT_SERVER_URL/alive" >/dev/null || { echo "The agent server does not answer. Start OpenHands first, or fix FACTORY_AGENT_SERVER_URL."; exit 1; }
profiles="$(curl -fsS -m 5 "$FACTORY_AGENT_SERVER_URL/api/agent-profiles" || true)"
for name in default Claude-code Oh-My-Pi; do
  echo "$profiles" | grep -q "\"name\":\"$name\"" || echo "WARNING: the agent server has no agent profile called '$name' (the factory needs default, Claude-code and Oh-My-Pi)."
done

trap 'kill 0' EXIT
( cd backend && uv sync -q && exec uv run uvicorn factory.main:app --host 127.0.0.1 --port "$BACKEND_PORT" ) &
( cd frontend && npm ci --silent && npm run build --silent && BACKEND_URL="http://127.0.0.1:$BACKEND_PORT" exec npx next start -H 127.0.0.1 -p "$WEB_PORT" ) &
echo
echo "Starting. Open  http://localhost:$WEB_PORT  once both say Ready. Press Ctrl-C to stop."
wait
