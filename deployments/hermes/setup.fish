#!/usr/bin/env fish
cd (dirname (status filename)); or exit 1
set -l url (tailscale status --json | python3 -c 'import json,sys
s=json.load(sys.stdin)
if s["BackendState"]!="Running": sys.exit("Tailscale must be running")
print("https://"+s["Self"]["DNSName"].rstrip("."))')
string match -qr '^https://[a-z0-9-]+\.[a-z0-9-]+\.ts\.net$' -- "$url"; or exit 1

function check_serve
    sudo tailscale serve status --json | python3 -c 'import json,sys
s=json.load(sys.stdin)
if not isinstance(s,dict) or any(s.values()):
    sys.exit("Existing Serve or Funnel configuration: stop and review it first")'
end
check_serve; or exit 1
if not test -e .env
    read -s -P 'Dedicated OpenRouter key ($10 total, no reset): ' key; or exit 1
    string match -qr '^sk-or-[a-zA-Z0-9_-]+$' -- "$key"; or exit 1
    umask 077
    printf 'HERMES_URL=%s\nOPENROUTER_API_KEY=%s\n' "$url" "$key" >? .env; or exit 1
    set -e key
end
grep -Fxq "HERMES_URL=$url" .env; or exit 1
sudo docker compose build; or exit 1
sudo docker compose run --rm hermes auth add nous; or exit 1
sudo docker compose run --rm hermes webapp register --public-url "$url"; or exit 1
sudo docker compose run --rm hermes plugins install hermes-mobile-app-connector; or exit 1
sudo docker compose run --rm hermes plugins enable hermes-mobile-app-connector; or exit 1
sudo docker compose up -d --wait --wait-timeout 240; or exit 1
set -l status_code (curl -sS --max-time 10 -o /dev/null -w '%{http_code}' http://127.0.0.1:9120/api/auth/me)
if test "$status_code" != 401
    echo "Expected 401 from the local Webapp. Leaving Serve off." >&2
    exit 1
end
check_serve; or exit 1
sudo tailscale serve --bg --https=443 http://127.0.0.1:9120; or exit 1
echo "Connect Hermes Mobile to $url"
