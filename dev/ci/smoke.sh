#!/bin/bash
# CI runners only: the project and volume names must never overlap real work.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true ]]
cd "$(dirname "$0")/.."
test ! -e .env
tmp=$(mktemp -d)
trap 'docker compose logs --tail 30 dev; docker compose down; rm -rf "$tmp" .env' EXIT
ssh-keygen -q -t ed25519 -N '' -f "$tmp/client"
cp "$tmp/client.pub" "$tmp/authorized_keys"
cp "$tmp/client" "$tmp/id_ed25519_or3ecr_m"
chmod 644 "$tmp/id_ed25519_or3ecr_m"
sed -e 's/^COMPOSE_PROFILES=.*/COMPOSE_PROFILES=/' \
    -e "s|^\\(.*_SECRETS=\\).*|\\1$tmp|" .env.example > .env
docker volume create or3-dev_or3-ssh-host
docker volume create destiny-director_dd-postgres-data
make up
make verify
docker compose exec -T dev bash -eu <<'SH'
test "$(id -u)" = 1001
test ! -e /var/run/docker.sock
for tool in opencode git gh ansible uv just cargo rustc clang llvm-ar railway psql mariadb playwright; do
    command -v "$tool"
done
for repo in /workspace/*; do test -w "$repo"; done
uv python find 3.12
python -c 'from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    p.chromium.launch(args=["--no-sandbox"]).close()'
SH
# Exercise SSH over the runner's bridge without publishing ports.
ip=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' dev)
opts=(-i "$tmp/client" -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile="$tmp/hosts")
ssh "${opts[@]}" -p 2222 "dev@$ip" 'opencode api get /api/info >/dev/null; and cargo --version'
ssh "${opts[@]}" -p 2222 -o ExitOnForwardFailure=yes \
    -L 127.0.0.1:14096:127.0.0.1:4096 -fNT -M -S "$tmp/control" "dev@$ip"
test "$(curl -sS -o /dev/null -w '%{http_code}' http://127.0.0.1:14096/api/info)" = 401
ssh -S "$tmp/control" -O exit "dev@$ip"
ssh "${opts[@]}" -p 2223 -o ExitOnForwardFailure=yes \
    -R 2236:127.0.0.1:22 -fNT -M -S "$tmp/phone" "dev@$ip"
if ssh -S "$tmp/phone" -p 2223 "dev@$ip" true; then exit 1; fi
ssh -S "$tmp/phone" -O exit "dev@$ip"
