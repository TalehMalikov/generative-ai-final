#!/usr/bin/env bash
# Makes our own CA and a certificate for "backend", signed by it.
# Output: certs/ca.pem, certs/server.pem, certs/server-key.pem. The CA's key is not kept.
set -euo pipefail

# Windows: stop Git Bash from turning "/CN=..." into a file path.
export MSYS_NO_PATHCONV=1

cd "$(dirname "$0")/.."
out=certs

# Scratch folder for the CA's key, deleted when the script ends.
tmp="$(mktemp -d "$out/.gen.XXXXXX")"
trap 'rm -rf "$tmp"' EXIT

# Minimal openssl config, for openssl builds that ship without one.
printf '[req]\ndistinguished_name = dn\n[dn]\n' > "$tmp/openssl.cnf"
export OPENSSL_CONF="$tmp/openssl.cnf"

# 1. The CA: a key, and a certificate it stamps itself, marked "may stamp" (10 years).
openssl req -x509 -newkey rsa:2048 -nodes -keyout "$tmp/ca-key.pem" -out "$out/ca.pem" \
  -days 3650 -subj "/CN=Wearable Backend Dev CA" \
  -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign"

# 2. The server: a key, and a request for a certificate named "backend".
openssl req -newkey rsa:2048 -nodes -keyout "$out/server-key.pem" -out "$tmp/server.csr" \
  -subj "/CN=backend"

# 3. The CA stamps it: for servers, for these names (825 days).
printf 'extendedKeyUsage=serverAuth\nsubjectAltName=DNS:backend,DNS:localhost,IP:127.0.0.1\n' > "$tmp/server.ext"
openssl x509 -req -in "$tmp/server.csr" -CA "$out/ca.pem" -CAkey "$tmp/ca-key.pem" \
  -set_serial "0x$(openssl rand -hex 16)" -days 825 -extfile "$tmp/server.ext" -out "$out/server.pem"

# 4. Check that the server certificate is stamped by the CA.
openssl verify -CAfile "$out/ca.pem" "$out/server.pem"
