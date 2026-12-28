#!/bin/bash
# CI runners only: the project and volume names must never overlap real work.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true ]]
cd "$(dirname "$0")/.."
test ! -e .env
tmp=$(mktemp -d)
test ! -e compose.override.yaml
trap 'docker compose logs --tail 30 dev github; docker compose down; rm -rf "$tmp" .env compose.override.yaml' EXIT
ssh-keygen -q -t ed25519 -N '' -f "$tmp/client"
cp "$tmp/client.pub" "$tmp/authorized_keys"
cp "$tmp/client" "$tmp/id_ed25519_or3ecr_m"
chmod 644 "$tmp/id_ed25519_or3ecr_m"
openssl genrsa -out "$tmp/github-app.pem" 2048
chmod 644 "$tmp/github-app.pem"
cat > compose.override.yaml <<'YAML'
services:
  github:
    network_mode: none
    command: ["python", "-I", "/run/fake-github.py"]
    volumes:
      - ./ci/fake-github.py:/run/fake-github.py:ro
YAML
sed -e 's/^COMPOSE_PROFILES=.*/COMPOSE_PROFILES=/' \
    -e 's/^HUB_GITHUB_APP_ID=.*/HUB_GITHUB_APP_ID=123/' \
    -e "s|^\\(.*_SECRETS=\\).*|\\1$tmp|" .env.example > .env
docker volume create or3-dev_or3-ssh-host
make up
make verify
docker compose exec -T dev bash -eu <<'SH'
test "$(id -u)" = 1001
test ! -e /var/run/docker.sock
test ! -e /run/github-app.pem
test ! -e /run/openrouter-key
test -w "$(dirname "$(command -v opencode)")"
test -w "$(dirname "$(command -v claude)")"
test -w /opt/npm-global/lib/node_modules
test ! -w "$HOME/.github-token/token"
printf 'protocol=https\nhost=github.com\n\n' | GIT_TERMINAL_PROMPT=0 git credential fill | grep -qx 'password=fixture'
for tool in opencode claude git gh glab ansible uv just cargo rustc clang llvm-ar psql mariadb playwright; do
    command -v "$tool"
done
for module in ansible.posix.authorized_key community.general.pacman community.docker.docker_compose_v2; do
    ansible-doc -j "$module" | python -c 'import json, sys; sys.exit(sys.argv[1] not in json.load(sys.stdin))' "$module"
done
claude --version
test -d "$HOME/src"
test -w "$HOME/src"
test -d "$HOME/.zed_server"
test -w "$HOME/.zed_server"
test ! -e /workspace
uv python find 3.12
python -c 'from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    p.chromium.launch(args=["--no-sandbox"]).close()'
SH
# Exercise SSH over the runner's bridge without publishing ports.
ip=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' dev)
opts=(-i "$tmp/client" -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile="$tmp/hosts")
ssh "${opts[@]}" -p 2222 "dev@$ip" 'opencode api get /api/info >/dev/null; and cargo --version; and test "$NPM_CONFIG_PREFIX" = /opt/npm-global; and test "$CLAUDE_CONFIG_DIR" = /home/dev/.config/claude'
ssh "${opts[@]}" -p 2222 -o ExitOnForwardFailure=yes \
    -L 127.0.0.1:14096:127.0.0.1:4096 -fNT -M -S "$tmp/control" "dev@$ip"
test "$(curl -sS -o /dev/null -w '%{http_code}' http://127.0.0.1:14096/api/info)" = 401
ssh -S "$tmp/control" -O exit "dev@$ip"
ssh "${opts[@]}" -p 2223 -o ExitOnForwardFailure=yes \
    -R 2236:127.0.0.1:22 -fNT -M -S "$tmp/phone" "dev@$ip"
if ssh -S "$tmp/phone" -p 2223 "dev@$ip" true; then exit 1; fi
ssh -S "$tmp/phone" -O exit "dev@$ip"
