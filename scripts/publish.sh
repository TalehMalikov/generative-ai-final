#!/usr/bin/env bash
# Puts the website on the internet through a Cloudflare quick tunnel and prints the address.
# Needs the site running (scripts/demo.sh); UI_PASSWORD in .env adds a password screen.
# Usage: bash scripts/publish.sh          start the public link
#        bash scripts/publish.sh stop     take it down (the site stays up on this machine)
set -euo pipefail
cd "$(dirname "$0")/.."

# take the link down
if [ "${1:-}" = "stop" ]; then
  docker compose --profile public stop tunnel
  exit 0
fi

# say whether the site will ask for a password; it is only checked for, never printed
if ! grep -qE '^UI_PASSWORD=.+' .env 2> /dev/null; then
  echo "No UI_PASSWORD in .env: the site is open to anyone with the link."
fi

# restart the website with the current settings, then start the tunnel
docker compose up -d ui
docker compose --profile public up -d tunnel

# wait for the address Cloudflare gives the tunnel, then print it
for _ in $(seq 30); do
  url=$(docker compose logs tunnel 2> /dev/null | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' | tail -1 || true)
  if [ -n "$url" ]; then
    echo "Public link: $url"
    exit 0
  fi
  sleep 2
done
echo "No address yet; see: docker compose logs tunnel"
exit 1
