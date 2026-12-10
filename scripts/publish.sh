#!/usr/bin/env bash
# Puts the website on the internet through a Cloudflare Tunnel, behind its password.
# Needs UI_PASSWORD and TUNNEL_TOKEN in .env, and the site already running (scripts/demo.sh).
# Usage: bash scripts/publish.sh          start the public link
#        bash scripts/publish.sh stop     take it down (the site stays up on this machine)
set -euo pipefail
cd "$(dirname "$0")/.."

# take the link down
if [ "${1:-}" = "stop" ]; then
  docker compose --profile public stop tunnel
  exit 0
fi

# never publish without a password; the values are only checked for, never printed
for name in UI_PASSWORD TUNNEL_TOKEN; do
  if ! grep -qE "^${name}=.+" .env 2> /dev/null; then
    echo "Set ${name} in .env first."
    exit 1
  fi
done

# restart the website so it asks for the password, then start the tunnel
docker compose up -d ui
docker compose --profile public up -d tunnel

# "Registered tunnel connection" in these lines means the link is live
sleep 8
docker compose logs --tail 6 tunnel
