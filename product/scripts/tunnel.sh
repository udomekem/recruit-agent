#!/usr/bin/env bash
# Phase 6: a public https URL for the local API, so Vapi can reach Sam's call brain.
# Cloudflare quick tunnel: free, no account, a new URL each run. Updates the Vapi
# assistant (make vapi-setup) with the new URL, then keeps the tunnel open (Ctrl+C stops).
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:$PATH"
name=recruit-agent-tunnel
docker rm -f "$name" >/dev/null 2>&1 || true
docker run -d --name "$name" --network host cloudflare/cloudflared:latest \
  tunnel --no-autoupdate --url http://localhost:8000 >/dev/null
url=""
for _ in $(seq 1 30); do
  url=$(docker logs "$name" 2>&1 | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' | head -1 || true)
  [ -n "$url" ] && break
  sleep 1
done
if [ -z "$url" ]; then
  echo "tunnel did not start; docker logs $name"; exit 1
fi
echo "tunnel: $url"
if grep -qE '^VAPI_PRIVATE_KEY=.+' .env; then
  uv run python -m scripts.vapi_setup --server-url "$url"
  echo "restart the API so it reads the assistant id: docker compose up -d api"
else
  echo "VAPI_PRIVATE_KEY not set: the tunnel is up but no assistant was updated"
fi
echo "Ctrl+C to stop the tunnel"
trap 'docker rm -f "$name" >/dev/null' EXIT
docker logs -f "$name" >/dev/null 2>&1
